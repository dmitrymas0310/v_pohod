from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polyline
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_osm_matching import way

from v_pohod.api import osm as api
from v_pohod.api import processing as processing_api
from v_pohod.db.session import get_db
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.osm.config import OSMSettings
from v_pohod.osm.schemas import OSMError
from v_pohod.osm.service import enrich_route
from v_pohod.repositories.osm import enqueue_enrichment, enrichment_view
from v_pohod.repositories.processed_routes import create_processed_route


class FixedOSM:
    def __init__(self, points):
        self.points = points
        self.calls = 0

    def get_objects(self, points):
        self.calls += 1
        return [
            way(
                100,
                [[p.lon, p.lat] for p in self.points],
                surface="sand",
                sac_scale="hiking",
                trail_visibility="good",
            )
        ], []


class FixedMatching:
    def match(self, points):
        return {
            "shape": polyline.encode([(p.lat, p.lon) for p in points], precision=6),
            "edges": [
                {
                    "way_id": 100,
                    "forward": True,
                    "begin_shape_index": i,
                    "end_shape_index": i + 1,
                    "travel_mode": "pedestrian",
                }
                for i in range(len(points) - 1)
            ],
            "matched_points": [
                {
                    "lat": p.lat,
                    "lon": p.lon,
                    "type": "matched",
                    "edge_index": min(i, len(points) - 2),
                }
                for i, p in enumerate(points)
            ],
        }


def route_and_run(sessions, config, content):
    with sessions() as db:
        route = create_processed_route(db, content, "", "", "", config)
        points = route.original_geometry
        route_id = route.id
        run, created = enqueue_enrichment(db, route_id, OSMSettings(_env_file=None))
        assert created
        return route_id, run.id, run.token, points


def test_osm_independent_and_reprocessing_preserves_results(sessions, config, kml_bytes):
    from v_pohod.processing.schemas import Point

    route_id, run_id, token, original = route_and_run(sessions, config, kml_bytes)
    provider = FixedOSM([Point.model_validate(p) for p in original])
    enrich_route(run_id, token, sessions, provider, FixedMatching())
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        assert route.original_file == kml_bytes
        assert route.original_geometry == original
        assert route.status == "PENDING"  # DEM not needed for OSM processing.
        view, published = enrichment_view(db, route_id)
        assert view["publishedVersion"] == 1
        assert sum(s["distanceM"] for s in published.segments) > 0
        saved_segments = published.segments
        run, created = enqueue_enrichment(db, route_id, OSMSettings())
        run_id, token = run.id, run.token
        assert created
        view, data = enrichment_view(db, route_id)
        assert view["isPreviousResult"]
        assert data.segments == saved_segments

    class Unavailable:
        def get_objects(self, points):
            raise OSMError("OSM_PROVIDER_UNAVAILABLE", "test")

    enrich_route(run_id, token, sessions, Unavailable(), FixedMatching())
    with sessions() as db:
        view, data = enrichment_view(db, route_id)
        assert view["status"] == "FAILED"
        assert view["publishedVersion"] == 1
        assert data.segments == saved_segments
        assert view["errors"][0]["code"] == "OSM_PROVIDER_UNAVAILABLE"
        assert len(view["runs"]) == 2


def test_mvp_skips_obstacle_detection(sessions, config, kml_bytes, monkeypatch):
    from v_pohod.osm.obstacles import ObstacleDetector
    from v_pohod.processing.schemas import Point

    def forbidden(*args, **kwargs):
        raise AssertionError("Obstacle detection must not run in MVP")

    monkeypatch.setattr(ObstacleDetector, "detect", forbidden)
    route_id, run_id, token, original = route_and_run(sessions, config, kml_bytes)
    enrich_route(
        run_id,
        token,
        sessions,
        FixedOSM([Point.model_validate(p) for p in original]),
        FixedMatching(),
    )
    with sessions() as db:
        view, run = enrichment_view(db, route_id)
        assert run.obstacles == [] and run.occurrences == []
        assert view["status"] != "FAILED"
        assert run.result["surfaces"]["coverage"] > 0


def test_simultaneous_jobs_once(sessions, config, kml_bytes):
    from v_pohod.processing.schemas import Point

    route_id, run_id, token, original = route_and_run(sessions, config, kml_bytes)
    provider = FixedOSM([Point.model_validate(p) for p in original])
    with sessions() as db:
        same, created = enqueue_enrichment(db, route_id, OSMSettings())
        assert not created and same.id == run_id
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(enrich_route, run_id, token, sessions, provider, FixedMatching())
            for _ in range(2)
        ]
        for future in futures:
            future.result()
    assert provider.calls == 1


def test_original_kml_with_fixed_osm(sessions, config):
    from v_pohod.processing.schemas import Point

    content = Path(__file__).with_name("fixtures").joinpath("kuzemkino.kml").read_bytes()
    route_id, run_id, token, original = route_and_run(sessions, config, content)
    provider = FixedOSM([Point.model_validate(p) for p in original])
    enrich_route(run_id, token, sessions, provider, FixedMatching())
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        view, run = enrichment_view(db, route_id)
        assert route.original_file == content
        assert route.original_geometry == original
        assert view["result"]["mapMatching"]["matchedDistanceM"] == pytest.approx(
            12743.092684, abs=0.001
        )
        assert sum(s["distanceM"] for s in run.segments) == pytest.approx(12743.092684, abs=0.001)
        assert sum(
            x["distanceM"] for x in view["result"]["surfaces"]["distribution"]
        ) == pytest.approx(12743.092684, abs=0.001)


def test_osm_api(sessions, config, kml_bytes, monkeypatch):
    from v_pohod.processing.schemas import Point

    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "", "", "", config)
        route_id = route.id
        provider = FixedOSM([Point.model_validate(p) for p in route.original_geometry])
    app = FastAPI()
    app.include_router(processing_api.router)
    app.include_router(api.router)

    def get_test_db():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = get_test_db

    def schedule(background, run):
        background.add_task(enrich_route, run.id, run.token, sessions, provider, FixedMatching())

    monkeypatch.setattr(api, "schedule_enrichment", schedule)
    with TestClient(app) as client:
        prefix = f"/api/v1/routes/{route_id}"
        assert client.get(prefix + "/osm-enrichment").json()["status"] == "NOT_STARTED"
        assert client.post(prefix + "/osm-enrichment").status_code == 202
        result = client.get(prefix + "/osm-enrichment").json()
        assert result["status"] in ("PARTIAL", "COMPLETED")
        assert client.get(prefix + "/segments").json()["segments"]
        assert "occurrences" in client.get(prefix + "/obstacles").json()
        assert client.get(prefix + "/osm-objects").json()["objects"]
        assert client.get(prefix + "/profile").json()["osmEnrichment"]["publishedVersion"] == 1


def test_expired_worker_cannot_publish(sessions, config, kml_bytes):
    from datetime import timedelta

    from v_pohod.models.osm import EnrichmentState
    from v_pohod.processing.schemas import Point
    from v_pohod.repositories.processed_routes import utcnow

    route_id, run_id, token, original = route_and_run(sessions, config, kml_bytes)

    class Replaced(FixedOSM):
        def get_objects(self, points):
            with sessions() as db:
                state = db.get(EnrichmentState, route_id)
                state.lease_until = utcnow() - timedelta(seconds=1)
                db.commit()
                new, created = enqueue_enrichment(db, route_id, OSMSettings())
                assert created and new.version == 2
            return super().get_objects(points)

    enrich_route(
        run_id,
        token,
        sessions,
        Replaced([Point.model_validate(p) for p in original]),
        FixedMatching(),
    )
    with sessions() as db:
        view, _ = enrichment_view(db, route_id)
        assert view["enrichmentVersion"] == 2
        assert view["status"] == "PENDING"
        assert view["publishedVersion"] is None


def test_successful_batches_preserve_loop_and_ids(sessions, config):
    from uuid import uuid4

    from v_pohod.osm.matching import match_in_batches, matching_samples
    from v_pohod.processing.geometry import process_geometry
    from v_pohod.processing.kml import ParsedKML
    from v_pohod.processing.schemas import Point

    points = [
        Point(lat=59, lon=28),
        Point(lat=59.001, lon=28.001),
        Point(lat=59.001, lon=28),
        Point(lat=59, lon=28.001),
        Point(lat=59, lon=28),
    ]
    geometry = process_geometry(ParsedKML("loop", points, "clampToGround"), config)
    osm_config = OSMSettings(trace_batch_size=10)
    samples = matching_samples(geometry, osm_config)
    objects, _ = FixedOSM(points).get_objects(points)
    route_id = str(uuid4())
    first, raw, warnings = match_in_batches(route_id, samples, objects, FixedMatching(), osm_config)
    second, _, _ = match_in_batches(route_id, samples, objects, FixedMatching(), osm_config)
    assert len(raw["batches"]) > 1 and not warnings
    assert all(s.match_status == "MATCHED" for s in first)
    assert sum(s.distance_m for s in first) == pytest.approx(geometry.distance)
    assert [s.segment_id for s in first] == [s.segment_id for s in second]
