import pytest

from v_pohod.processing.archive import parse_track
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.gpx import parse_gpx


def document(body, version="1.1", namespace=True):
    ns = f' xmlns="http://www.topografix.com/GPX/{version.replace(".", "/")}"' if namespace else ""
    return f'<gpx version="{version}" creator="Test"{ns}>{body}</gpx>'.encode()


POINTS = '<trkpt lat="60" lon="30"><ele>123</ele><time>2026-10-01T09:00:00Z</time></trkpt><trkpt lat="60.01" lon="30.02"/><trkpt lat="60" lon="30"><ele>125</ele></trkpt>'


@pytest.mark.parametrize("version", ["1.0", "1.1"])
@pytest.mark.parametrize("namespace", [True, False])
def test_track_order_altitudes_and_detection(config, version, namespace):
    content = document(
        f"<trk><name>Recorded track</name><trkseg>{POINTS}</trkseg></trk>", version, namespace
    )
    parsed, source_format, entry = parse_track(content, config)
    assert source_format == "GPX" and entry is None
    assert parsed.name == "Recorded track"
    assert parsed.points[0].altitude == 123
    assert parsed.points[1].altitude is None
    assert parsed.points[2].altitude == 125
    assert parsed.points[0].lat == parsed.points[2].lat
    assert parsed.points[0].lon == 30


def test_route_and_waypoints(config):
    content = document(
        '<wpt lat="50" lon="20"/><rte><name>Planned route</name><rtept lat="60" lon="30"/><rtept lat="60.01" lon="30.02"/></rte>'
    )
    parsed = parse_gpx(content, config)
    assert parsed.name == "Planned route" and len(parsed.points) == 2


@pytest.mark.parametrize(
    "body",
    [
        "<trk><trkseg>" + POINTS + "</trkseg><trkseg>" + POINTS + "</trkseg></trk>",
        "<trk><trkseg>" + POINTS + "</trkseg></trk><trk><trkseg>" + POINTS + "</trkseg></trk>",
        "<rte/><trk><trkseg>" + POINTS + "</trkseg></trk>",
        '<wpt lat="60" lon="30"/>',
    ],
)
def test_disconnected_or_multiple_geometries_rejected(config, body):
    with pytest.raises(ProcessingError) as error:
        parse_gpx(document(body), config)
    assert error.value.code == "UNSUPPORTED_GEOMETRY"


@pytest.mark.parametrize(
    "points",
    [
        '<trkpt lat="91" lon="30"/><trkpt lat="60" lon="30"/>',
        '<trkpt lat="nan" lon="30"/><trkpt lat="60" lon="30"/>',
        '<trkpt lat="60" lon="inf"/><trkpt lat="60" lon="30"/>',
        '<trkpt lat="60" lon="30"><ele>nan</ele></trkpt><trkpt lat="60.01" lon="30"/>',
        '<trkpt lon="30"/><trkpt lat="60" lon="30"/>',
        '<trkpt lat="60" lon="30"/><trkpt lat="60" lon="30"/>',
    ],
)
def test_invalid_coordinates(config, points):
    with pytest.raises(ProcessingError):
        parse_gpx(document(f"<trk><trkseg>{points}</trkseg></trk>"), config)


def test_unsafe_xml_limits_and_encoding(config):
    unsafe = b'<!DOCTYPE gpx [<!ENTITY x SYSTEM "file:///etc/passwd">]><gpx version="1.1"><name>&x;</name></gpx>'
    with pytest.raises(ProcessingError) as error:
        parse_gpx(unsafe, config)
    assert error.value.code == "INVALID_GPX"
    content = document(f"<trk><trkseg>{POINTS}</trkseg></trk>")
    with pytest.raises(ProcessingError):
        parse_gpx(content, config.model_copy(update={"max_geometry_points": 2}))
    with pytest.raises(ProcessingError):
        parse_gpx(content, config.model_copy(update={"max_file_bytes": 10}))
    utf16 = ('<?xml version="1.0" encoding="UTF-16"?>' + content.decode()).encode("utf-16")
    assert len(parse_gpx(utf16, config).points) == 3
