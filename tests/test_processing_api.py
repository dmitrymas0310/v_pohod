from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FlatProvider
from fastapi import FastAPI
from fastapi.testclient import TestClient

from v_pohod.api import processing as api
from v_pohod.api import upload_limit
from v_pohod.api.upload_limit import UploadLimitMiddleware
from v_pohod.db.session import get_db
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.processing.errors import ElevationUnavailable
from v_pohod.processing.service import process_route
from v_pohod.repositories.processed_routes import (
    create_processed_route,
    enqueue_reprocessing,
    recoverable_jobs,
    utcnow,
)
from v_pohod.ui.processing import router as ui_router


@pytest.fixture
def client(sessions, config, monkeypatch):
    app = FastAPI()
    app.include_router(api.router)
    app.include_router(ui_router)
    app.add_middleware(UploadLimitMiddleware)

    def db_dependency():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = db_dependency
    monkeypatch.setattr(api, "processing_settings", config)
    monkeypatch.setattr(upload_limit, "processing_settings", config)

    def schedule(background, route_id, token):
        background.add_task(process_route, route_id, token, sessions, FlatProvider())

    monkeypatch.setattr(api, "schedule_processing", schedule)
    with TestClient(app) as result:
        yield result


def test_import_profile_and_original(client, kml_bytes):
    response = client.post(
        "/api/v1/routes/import",
        files={"file": ("loop.kml", kml_bytes)},
        data={"source": "Test", "sourceUrl": "https://example.org/track"},
    )
    assert response.status_code == 202
    route_id = response.json()["routeId"]
    assert response.json()["processingStatus"] == "PENDING"
    prefix = f"/api/v1/routes/{route_id}"
    status = client.get(prefix + "/processing").json()
    assert status["status"] == "READY"
    profile = client.get(prefix + "/profile").json()
    assert profile["name"] == "Test loop"
    assert profile["metrics"]["distance2dM"] > 0
    assert profile["metrics"]["distance3dM"] == pytest.approx(profile["metrics"]["distance2dM"])
    assert profile["metrics"]["elevationGainM"] == 0
    assert profile["geometry"]["isClosed"]
    assert profile["geometry"]["hasRepeatedSections"]
    assert profile["source"]["sourceUrl"] == "https://example.org/track"
    assert client.get(prefix + "/source").content == kml_bytes
    detail = client.get(f"/tracks/{route_id}")
    assert detail.status_code == 200
    assert "elevation-chart" in detail.text and "route-map-" in detail.text
    assert client.get("/tracks").status_code == 200
    geometry = client.get(prefix + "/geometry").json()["coordinates"]
    assert len(geometry) == 6
    assert geometry[1] == geometry[3]
    assert geometry[0][2] == 100
    elevations = client.get(prefix + "/elevation-profile").json()
    assert elevations["points"][0]["rawElevationM"] == 100
    assert elevations["segments"][0]["slopePct"] == 0
    response = client.post(prefix + "/reprocess")
    assert response.status_code == 202
    assert client.get(prefix + "/processing").json()["status"] == "READY"

    assert client.get(prefix + "/source").content == kml_bytes


def test_gpx_upload_processing_download_and_reprocess(client):
    content = b'<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>GPS walk</name><trkseg><trkpt lat="60" lon="30"><ele>10</ele></trkpt><trkpt lat="60.001" lon="30.002"><ele>20</ele></trkpt><trkpt lat="60" lon="30"/></trkseg></trk></gpx>'
    response = client.post(
        "/api/v1/routes/import", files={"file": ("recording.GPX", content, "application/gpx+xml")}
    )
    assert response.status_code == 202
    rid = response.json()["routeId"]
    prefix = f"/api/v1/routes/{rid}"
    profile = client.get(prefix + "/profile").json()
    assert profile["source"]["format"] == "GPX"
    assert profile["name"] == "GPS walk"
    assert profile["metrics"]["distance2dM"] > 0
    assert client.get(prefix + "/processing").json()["status"] == "READY"
    source = client.get(prefix + "/source")
    assert source.content == content
    assert source.headers["content-type"].startswith("application/gpx+xml")
    assert ".gpx" in source.headers["content-disposition"]
    assert client.get(prefix + "/geometry").json()["coordinates"][0] == [30, 60, 10]
    assert client.get(f"/tracks/{rid}").status_code == 200
    assert client.post(prefix + "/reprocess").status_code == 202
    assert client.get(prefix + "/profile").json()["source"]["format"] == "GPX"
    assert ".gpx,.kml,.kmz" in client.get("/tracks").text
    assert client.get(prefix + "/source").content == content


def test_import_rejects_invalid_and_large(client, config):
    response = client.post("/api/v1/routes/import", files={"file": ("bad.kml", b"bad")})
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_KML"
    config.max_file_bytes = 20
    assert (
        client.post("/api/v1/routes/import", files={"file": ("big.kml", b"a" * 21)}).status_code
        == 413
    )
    assert (
        client.get("/api/v1/routes/00000000-0000-0000-0000-000000000000/profile").status_code == 404
    )


@pytest.mark.parametrize("missing", [False, True])
def test_unavailable_or_missing_dem(sessions, config, kml_bytes, missing):
    class Provider(FlatProvider):
        def get_elevations(self, points):
            if missing:
                return [100] + [None] * (len(points) - 1)
            raise ElevationUnavailable()

    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "", "", "", config)
        route_id, token = route.id, route.run_token
    process_route(route_id, token, sessions, Provider())
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        assert route.status == "PARTIALLY_PROCESSED"
        metrics = route.profile["metrics"]
        assert metrics["distance2dM"] > 0
        assert metrics["distance3dM"] is None
        assert metrics["elevationGainM"] is None
        assert metrics["estimatedMovingTimeMin"] is None
        if missing:
            assert route.elevation_profile[1]["elevationM"] is None


def test_duplicate_job_and_reprocess_are_idempotent(sessions, config, kml_bytes):
    calls = []

    class Provider(FlatProvider):
        def get_elevations(self, points):
            calls.append(1)
            return super().get_elevations(points)

    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "", "", "", config)
        route_id, token = route.id, route.run_token
        assert enqueue_reprocessing(db, route, config) == token
        assert recoverable_jobs(db) == [(route_id, token)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(process_route, route_id, token, sessions, Provider()) for _ in range(2)]
        for job in jobs:
            job.result()
    assert calls == [1]
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        new_token = enqueue_reprocessing(db, route, config)
        assert new_token != token
    process_route(route_id, token, sessions, Provider())
    assert calls == [1]
    process_route(route_id, new_token, sessions, Provider())
    assert calls == [1, 1]


def test_expired_job_recovery(sessions, config, kml_bytes):
    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "", "", "", config)
        route.status = "ELEVATION_ENRICHING"
        route.lease_until = utcnow() - timedelta(seconds=1)
        db.commit()
        route_id, token = route.id, route.run_token
    process_route(route_id, token, sessions, FlatProvider())
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        assert route.status == "READY"
        assert route.run_token != token


def test_streamed_upload_limit(client, config):
    config.max_file_bytes = 20
    boundary = "test-boundary"

    def chunks():
        yield f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="big.kml"\r\n\r\n'.encode()
        yield b"x" * (70 * 1024)
        yield f"\r\n--{boundary}--\r\n".encode()

    response = client.post(
        "/api/v1/routes/import",
        content=chunks(),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 413


def test_expired_worker_cannot_overwrite_new_run(sessions, config, kml_bytes):
    class Provider(FlatProvider):
        def get_elevations(self, points):
            with sessions() as db:
                route = db.get(ProcessedRoute, route_id)
                route.lease_until = utcnow() - timedelta(seconds=1)
                db.commit()
                new_token = enqueue_reprocessing(db, route, config)
            process_route(route_id, new_token, sessions, FlatProvider())
            return [200] * len(points)

    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "", "", "", config)
        route_id, token = route.id, route.run_token
    process_route(route_id, token, sessions, Provider())
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        assert route.status == "READY"
        assert route.elevation_profile[0]["rawElevationM"] == 100


def test_original_kml_api(client):
    content = Path(__file__).with_name("fixtures").joinpath("kuzemkino.kml").read_bytes()
    response = client.post("/api/v1/routes/import", files={"file": ("kuzemkino.kml", content)})
    assert response.status_code == 202
    prefix = f"/api/v1/routes/{response.json()['routeId']}"
    profile = client.get(prefix + "/profile").json()
    assert profile["processing"]["status"] == "READY"
    assert profile["geometry"]["originalPointCount"] == 191
    assert profile["geometry"]["hasRepeatedSections"]
    assert profile["metrics"]["distance2dM"] == pytest.approx(12743.092684, abs=0.001)
    assert client.get(prefix + "/source").content == content


def test_fallback_metadata(sessions, config, kml_bytes):

    import httpx
    from test_elevation_provider import response

    from v_pohod.processing.elevation import OpenTopoDataProvider, RequestLimiter

    def handler(request):
        return response(request, missing=request.url.path.endswith("srtm90m"))

    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "", "", "", config)
        route_id, token = route.id, route.run_token
    process_route(route_id, token, sessions, provider)
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        assert route.status == "READY"
        assert route.profile["elevation"]["dataset"] == "mapzen"
        assert route.profile["elevation"]["datasetsUsed"] == ["mapzen"]
        assert route.profile["elevation"]["fallbackSampleCount"] == len(route.elevation_profile)
        assert all(p["elevationDataset"] == "mapzen" for p in route.elevation_profile)
        assert "DEM_FALLBACK_USED" in [w["code"] for w in route.profile["processing"]["warnings"]]
