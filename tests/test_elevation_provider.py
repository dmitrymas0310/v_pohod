from __future__ import annotations

import json
import os

import httpx
import pytest

from v_pohod.processing.elevation import OpenTopoDataProvider, RequestLimiter
from v_pohod.processing.errors import ElevationUnavailable
from v_pohod.processing.schemas import ElevationSample


def response(request, missing=False):
    data = json.loads(request.content)
    locations = [list(map(float, point.split(","))) for point in data["locations"].split("|")]
    return httpx.Response(
        200,
        json={
            "status": "OK",
            "results": [
                {
                    "elevation": None if missing else 123.0,
                    "dataset": request.url.path.rsplit("/", 1)[-1],
                    "location": {"lat": lat, "lng": lon},
                }
                for lat, lon in locations
            ],
        },
    )


def test_batches_order_and_null(config):
    config.dem_fallback_dataset = ""
    config.dem_batch_size = 2
    calls = []

    def handler(request):
        calls.append(json.loads(request.content)["locations"])
        return response(request, missing=True)

    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    points = [ElevationSample(lat=59 + i * 0.001, lon=28, distance_m=i * 30) for i in range(5)]
    assert provider.get_elevations(points) == [None] * 5
    assert len(calls) == 3
    assert calls[0].startswith("59.0000000000,28.0000000000")


def test_transient_retry(config):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else response(request)

    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    assert provider.get_elevations([ElevationSample(lat=59, lon=28, distance_m=0)]) == [123]
    assert len(calls) == 3


@pytest.mark.parametrize(
    "kind", ["timeout", "invalid", "wrong_location", "wrong_dataset", "nonfinite", "forbidden"]
)
def test_bad_response(config, kind):
    calls = []

    def handler(request):
        calls.append(1)
        if kind == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        if kind == "invalid":
            return httpx.Response(200, json={"status": "OK", "results": []})
        if kind == "forbidden":
            return httpx.Response(403)
        data = json.loads(response(request).content)
        if kind == "wrong_location":
            data["results"][0]["location"]["lat"] = 1
        if kind == "wrong_dataset":
            data["results"][0]["dataset"] = "other"
        if kind == "nonfinite":
            data["results"][0]["elevation"] = "nan"
        return httpx.Response(200, json=data)

    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    with pytest.raises(ElevationUnavailable):
        provider.get_elevations([ElevationSample(lat=59, lon=28, distance_m=0)])
    assert len(calls) == (3 if kind == "timeout" else 1)


def test_daily_quota(config):
    config.dem_daily_request_limit = 1
    limiter = RequestLimiter()
    limiter.acquire(config)
    with pytest.raises(ElevationUnavailable):
        limiter.acquire(config)


@pytest.mark.parametrize("all_missing", [False, True])
def test_fallback_only_missing_preserves_order(config, all_missing):
    calls = []

    def handler(request):
        calls.append((request.url.path, json.loads(request.content)["locations"]))
        data = json.loads(response(request).content)
        if request.url.path.endswith("srtm90m"):
            for i, result in enumerate(data["results"]):
                result["elevation"] = None if all_missing or i != 1 else 123
        else:
            for result in data["results"]:
                result["elevation"] = result["location"]["lat"]
        return httpx.Response(200, json=data)

    points = [ElevationSample(lat=60 + i * 0.001, lon=28, distance_m=i * 30) for i in range(3)]
    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    values = provider.get_elevations(points)
    assert values == [60, 60.001 if all_missing else 123, 60.002]
    assert provider.sample_datasets == ["mapzen", "mapzen" if all_missing else "srtm90m", "mapzen"]
    assert len(calls) == 2
    assert len(calls[1][1].split("|")) == (3 if all_missing else 2)


@pytest.mark.parametrize("failure", ["null", "unavailable", "wrong_dataset"])
def test_fallback_failure_does_not_erase_primary(config, failure):
    def handler(request):
        if request.url.path.endswith("mapzen") and failure == "unavailable":
            return httpx.Response(503)
        data = json.loads(response(request).content)
        if request.url.path.endswith("srtm90m"):
            data["results"][1]["elevation"] = None
        else:
            data["results"][0]["elevation"] = None
            if failure == "wrong_dataset":
                data["results"][0]["dataset"] = "unexpected"
        return httpx.Response(200, json=data)

    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    assert provider.get_elevations(
        [
            ElevationSample(lat=60, lon=28, distance_m=0),
            ElevationSample(lat=60.001, lon=28, distance_m=30),
        ]
    ) == [123, None]
    assert provider.sample_datasets == ["srtm90m", None]
    assert provider.fallback_unavailable == (failure != "null")


def test_fallback_not_requested_when_primary_complete(config):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return response(request)

    provider = OpenTopoDataProvider(config, httpx.MockTransport(handler), RequestLimiter())
    assert provider.get_elevations([ElevationSample(lat=59, lon=28, distance_m=0)]) == [123]
    assert calls == ["/v1/srtm90m"]


@pytest.mark.live_dem
@pytest.mark.skipif(os.environ.get("RUN_LIVE_DEM") != "1", reason="Opt-in external API test")
def test_live_dem(config):
    provider = OpenTopoDataProvider(config)
    heights = provider.get_elevations([ElevationSample(lat=59.582723, lon=28.166780, distance_m=0)])
    assert len(heights) == 1
    assert heights[0] is not None
