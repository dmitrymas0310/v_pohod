from datetime import datetime, timezone

import httpx
import pytest

from v_pohod.osm.config import OSMSettings
from v_pohod.osm.http import ExternalJSONClient, validate_endpoint
from v_pohod.osm.provider import OverpassProvider, normalize_objects
from v_pohod.osm.schemas import OSMError
from v_pohod.osm.spatial import search_boxes
from v_pohod.processing.schemas import Point


def test_normalize_tags_and_version():
    payload = {
        "elements": [
            {
                "id": 10,
                "type": "way",
                "nodes": [1, 2],
                "tags": {"highway": "path", "surface": "sand"},
                "version": 4,
                "geometry": [{"lat": 59, "lon": 28}, {"lat": 59.001, "lon": 28}],
            }
        ]
    }
    objects, warnings = normalize_objects(payload, datetime.now(timezone.utc), OSMSettings())
    assert objects[0].tags["surface"] == "sand"
    assert objects[0].data_version.endswith(":v4")
    assert objects[0].node_ids == [1, 2]
    assert not warnings


def test_provider_cache(sessions):
    config = OSMSettings(_env_file=None, min_interval_s=0)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"elements": []})

    provider = OverpassProvider(config, sessions, httpx.MockTransport(handler))
    points = [Point(lat=59, lon=28), Point(lat=59.001, lon=28)]
    assert provider.get_objects(points) == ([], [])
    assert provider.get_objects(points) == ([], [])
    assert calls == [1]


def test_public_url_validation():
    with pytest.raises(ValueError):
        OSMSettings(overpass_url="https://127.0.0.1/api")
    with pytest.raises(OSMError):
        validate_endpoint("https://unexpected.example/api", OSMSettings(), resolve=False)


def test_response_size_and_retry():
    config = OSMSettings(_env_file=None, min_interval_s=0, retry_backoff_s=0, max_response_bytes=10)
    client = ExternalJSONClient(
        config, httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 11))
    )
    with pytest.raises(OSMError) as error:
        client.post(config.overpass_url, form={"data": "test"})
    assert error.value.code == "OSM_INVALID_RESPONSE"
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={})

    config.max_response_bytes = 1000
    client = ExternalJSONClient(config, httpx.MockTransport(handler))
    assert client.post(config.overpass_url, json_body={}) == {}
    assert len(calls) == 3


def test_invalid_response_and_bbox():
    with pytest.raises(OSMError):
        normalize_objects(
            {"remark": "timeout", "elements": []}, datetime.now(timezone.utc), OSMSettings()
        )
    points = [Point(lat=59, lon=28), Point(lat=59.3, lon=28)]
    boxes = search_boxes(points, OSMSettings())
    assert len(boxes) > 1
    assert all(s < n and w < e for s, w, n, e in boxes)


def test_overpass_timeout_remark_is_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(
            200,
            json={"remark": "runtime error: Query timed out timeout"}
            if len(calls) == 1
            else {"elements": []},
        )

    config = OSMSettings(min_interval_s=0, retry_backoff_s=0)
    assert ExternalJSONClient(config, httpx.MockTransport(handler)).post(config.overpass_url) == {
        "elements": []
    }
    assert len(calls) == 2
