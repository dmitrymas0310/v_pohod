import copy

from v_pohod.ui.html import track_map
from v_pohod.ui.surface_diagnostics import surface_diagnostics


def segment(index, status="MATCHED", surface="UNKNOWN", raw=None, way=1):
    return {
        "segmentId": str(index),
        "matchStatus": status,
        "surface": surface,
        "rawSurface": raw,
        "osmWayId": way,
        "startDistanceM": index * 20,
        "endDistanceM": (index + 1) * 20,
        "distanceM": 20,
        "geometry": {"type": "LineString", "coordinates": [[index, 60], [index + 1, 60]]},
    }


def test_diagnostic_reasons_and_balance():
    segments = [
        segment(0, surface="ASPHALT"),
        segment(1),
        segment(2, "AMBIGUOUS"),
        segment(3, "UNMATCHED"),
        segment(4, raw="pebblestone"),
        segment(5, way=99),
    ]
    data = surface_diagnostics(segments, [{"osmId": 1, "osmType": "way"}])
    assert data["totalDistanceM"] == 120
    assert sum(r["distanceM"] for r in data["reasons"]) == 100
    assert {r["key"] for r in data["reasons"]} == {
        "NO_SURFACE_TAG",
        "AMBIGUOUS",
        "UNMATCHED",
        "UNSUPPORTED_SURFACE",
        "NO_OSM_OBJECT",
    }
    assert data["groups"][3]["rawSurfaces"] == ["pebblestone"]


def test_grouping_preserves_order_returns_and_input():
    segments = [segment(0), segment(1), segment(2, surface="ASPHALT"), segment(3)]
    segments[1]["geometry"]["coordinates"][1] = [0, 60]
    before = copy.deepcopy(segments)
    data = surface_diagnostics(segments, [{"osmId": 1, "osmType": "way"}])
    assert len(data["groups"]) == 2
    assert data["groups"][0]["segmentIds"] == ["0", "1"]
    assert data["groups"][0]["geometry"]["coordinates"] == [[0, 60], [1, 60], [0, 60]]
    assert data["groups"][0]["distanceM"] == 40
    assert segments == before


def test_disconnected_geometry_not_joined_and_empty():
    segments = [segment(0), segment(1)]
    segments[1]["geometry"]["coordinates"][0] = [5, 60]
    assert len(surface_diagnostics(segments, [{"osmId": 1, "osmType": "way"}])["groups"]) == 2
    assert surface_diagnostics([], []) == {"groups": [], "reasons": [], "totalDistanceM": 0}


def test_map_contains_filters_focus_and_safe_json():
    data = surface_diagnostics(
        [segment(0, raw="</script><script>alert(1)</script>")], [{"osmId": 1, "osmType": "way"}]
    )
    html = track_map("test", [{"lat": 60, "lon": 30}, {"lat": 60.1, "lon": 30}], diagnostics=data)
    assert "Диагностика поверхности" in html
    assert "check.addEventListener('change'" in html
    assert "map.fitBounds(layer.getBounds()" in html
    assert "</script><script>alert(1)</script>" not in html
    assert "popup.append(raw)" in html
