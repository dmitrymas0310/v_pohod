from datetime import datetime, timezone
from uuid import uuid4

import polyline
import pytest

from v_pohod.osm.config import OSMSettings
from v_pohod.osm.matching import (
    MapMatchingProcessor,
    match_in_batches,
    matching_samples,
)
from v_pohod.osm.schemas import OSMObject
from v_pohod.osm.surfaces import SurfaceAnalyzer
from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.geometry import process_geometry
from v_pohod.processing.kml import ParsedKML
from v_pohod.processing.schemas import Point


def way(osm_id, coordinates, **tags):
    return OSMObject(
        osm_id=osm_id,
        osm_type="way",
        tags={"highway": "path", **tags},
        geometry={"type": "LineString", "coordinates": coordinates},
        retrieved_at=datetime.now(timezone.utc),
    )


def straight_fixture(offset=0, repeated=False):
    a, b = Point(lat=59, lon=28), Point(lat=59, lon=28.001)
    geometry = process_geometry(
        ParsedKML("test", [a, b, a] if repeated else [a, b], "clampToGround"), ProcessingSettings()
    )
    samples = matching_samples(geometry, OSMSettings(_env_file=None))
    path = [[p.lat + offset, p.lon] for p in samples]
    edges, matched = [], []
    turn = next((i for i, p in enumerate(samples) if p.lon == b.lon), len(samples) - 1)
    bounds = [(0, turn, True)] + ([(turn, len(samples) - 1, False)] if repeated else [])
    for start, end, forward in bounds:
        edges.append(
            {
                "way_id": 100,
                "forward": forward,
                "begin_shape_index": start,
                "end_shape_index": end,
                "travel_mode": "pedestrian",
            }
        )
    for i, p in enumerate(samples):
        edge = 0 if i <= turn else 1
        matched.append({"lat": p.lat + offset, "lon": p.lon, "edge_index": edge, "type": "matched"})
    response = {
        "shape": polyline.encode(path, precision=6),
        "edges": edges,
        "matched_points": matched,
    }
    return (
        geometry,
        samples,
        response,
        [way(100, [[a.lon, a.lat + offset], [b.lon, b.lat + offset]], surface="ground")],
    )


@pytest.mark.parametrize("offset", [0, 0.00005])
def test_exact_and_shifted_match(offset):
    geometry, samples, response, objects = straight_fixture(offset)
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, objects, response)
    assert all(s.match_status == "MATCHED" for s in segments)
    assert sum(s.distance_m for s in segments) == pytest.approx(geometry.distance)


def test_parallel_ambiguous_and_surface_unknown():
    geometry, samples, response, objects = straight_fixture()
    objects.append(way(200, [[28, 59.00002], [28.001, 59.00002]], surface="asphalt"))
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, objects, response)
    assert all(s.match_status == "AMBIGUOUS" for s in segments)
    result = SurfaceAnalyzer().analyze(segments, objects, geometry.distance)
    assert result["surfaces"]["coverage"] == 0


def test_return_preserved_and_surface_counted_twice():
    geometry, samples, response, objects = straight_fixture(repeated=True)
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, objects, response)
    assert sum(s.distance_m for s in segments) == pytest.approx(geometry.distance)
    assert any(s.direction == "BACKWARD" for s in segments)
    surfaces = SurfaceAnalyzer().analyze(segments, objects, geometry.distance)["surfaces"]
    assert surfaces["coverage"] == 1
    assert next(v for v in surfaces["distribution"] if v["type"] == "GROUND")[
        "distanceM"
    ] == pytest.approx(geometry.distance)


def test_missing_way_and_unmatched():
    geometry, samples, response, objects = straight_fixture()
    response["matched_points"][0]["type"] = "unmatched"
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, [], response)
    assert segments[0].match_status == "UNMATCHED"
    assert segments[-1].match_status == "AMBIGUOUS"
    assert "OSM_WAY_NOT_FOUND" in segments[-1].warnings


def test_shortcut_and_wrong_order_rejected():
    _, samples, response, objects = straight_fixture()
    response["matched_points"][1]["lon"] = samples[-1].lon
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, objects, response)
    assert any(s.match_status != "MATCHED" for s in segments)


def test_unknown_surface_and_scales():
    geometry, samples, response, objects = straight_fixture()
    objects[0].tags.update(surface="mystery", sac_scale="strolling", trail_visibility="good")
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, objects, response)
    summary = SurfaceAnalyzer().analyze(segments, objects, geometry.distance)
    assert summary["surfaces"]["coverage"] == 0
    assert summary["sacScale"]["coverage"] == 1
    assert segments[0].raw_surface == "mystery"
    assert segments[0].sac_scale == "STROLLING"


def test_failed_batches_are_unmatched():
    from v_pohod.osm.schemas import OSMError

    class Unavailable:
        def match(self, points):
            raise OSMError("MAP_MATCHING_FAILED", "test")

    geometry, samples, _, objects = straight_fixture()
    config = OSMSettings(trace_batch_size=10)
    segments, _, warnings = match_in_batches(str(uuid4()), samples, objects, Unavailable(), config)
    assert all(s.match_status == "UNMATCHED" for s in segments)
    assert sum(s.distance_m for s in segments) == pytest.approx(geometry.distance)
    assert warnings == ["MAP_MATCHING_FAILED"]


def test_surface_mixture_and_missing_tags():
    geometry, samples, response, objects = straight_fixture()
    segments = MapMatchingProcessor(OSMSettings()).process(str(uuid4()), samples, objects, response)
    objects.append(way(200, [[28, 59], [28.001, 59]], surface="sand"))
    objects.append(way(300, [[28, 59], [28.001, 59]]))
    segments[0].osm_way_id = 200
    segments[1].osm_way_id = 300
    result = SurfaceAnalyzer().analyze(segments, objects, geometry.distance)["surfaces"]
    lengths = {row["type"]: row["distanceM"] for row in result["distribution"]}
    assert lengths["SAND"] == pytest.approx(segments[0].distance_m)
    assert lengths["UNKNOWN"] == pytest.approx(segments[1].distance_m)
    assert sum(lengths.values()) == pytest.approx(geometry.distance)
