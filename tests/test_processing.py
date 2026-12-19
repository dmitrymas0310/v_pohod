from __future__ import annotations

import math
from pathlib import Path

import pytest
from geographiclib.geodesic import Geodesic

from v_pohod.processing.elevation import build_elevation_profile, smooth_elevations
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.geometry import process_geometry, sample_geometry
from v_pohod.processing.kml import ParsedKML, parse_kml
from v_pohod.processing.metrics import calculate_metrics, tobler_speed_kmh
from v_pohod.processing.schemas import ElevationSample, Point


def profile(distances, heights):
    return [
        ElevationSample(lat=0, lon=0, distance_m=d, elevation_m=h)
        for d, h in zip(distances, heights)
    ]


def test_flat(config):
    metrics, segments = calculate_metrics(profile([0, 1000], [100, 100]), config)
    assert metrics.distance3d_m == metrics.distance2d_m == 1000
    assert metrics.elevation_gain_m == metrics.elevation_loss_m == 0
    speed = 6 * math.exp(-0.175)
    assert tobler_speed_kmh(0, config) == pytest.approx(speed)
    assert metrics.estimated_moving_time_min == pytest.approx(60 / speed)
    assert metrics.estimated_total_time_min == pytest.approx(60 / speed * 1.15)
    assert segments[0].slope == 0


def test_ascent(config):
    metrics, segments = calculate_metrics(profile([0, 1000], [0, 100]), config)
    assert metrics.distance3d_m == pytest.approx(math.hypot(1000, 100))
    assert metrics.elevation_gain_m == 100
    assert metrics.elevation_loss_m == 0
    assert segments[0].slope == pytest.approx(0.1)
    assert metrics.max_ascent_slope_pct == 10


def test_ascent_descent(config):
    metrics, segments = calculate_metrics(profile([0, 500, 1000], [100, 150, 120]), config)
    assert metrics.elevation_gain_m == 50
    assert metrics.elevation_loss_m == 30
    assert metrics.distance3d_m == pytest.approx(math.hypot(500, 50) + math.hypot(500, 30))
    assert metrics.max_descent_slope_pct == -6
    assert segments[1].slope_pct == -6
    assert metrics.elevation_gain_m - metrics.elevation_loss_m == 20


def test_repeated_section_and_sampling(config):
    end = Geodesic.WGS84.Direct(59, 28, 90, 1000)
    a, b = Point(lat=59, lon=28), Point(lat=end["lat2"], lon=end["lon2"])
    geometry = process_geometry(ParsedKML("test", [a, b, a], "clampToGround"), config)
    assert geometry.distance == pytest.approx(2000, abs=1e-5)
    assert geometry.metadata.is_closed
    assert geometry.metadata.has_repeated_sections
    samples = sample_geometry(geometry, config)
    assert samples[0].distance_m == 0
    assert samples[-1].distance_m == pytest.approx(2000)
    assert any(p.lat == b.lat and p.lon == b.lon for p in samples)
    assert all(0 < q.distance_m - p.distance_m <= 30 + 1e-6 for p, q in zip(samples, samples[1:]))


def test_preserves_short_branch_and_antimeridian(config):
    points = [
        Point(lon=179.999, lat=0),
        Point(lon=-179.999, lat=0),
        Point(lon=-179.999, lat=0.00001),
        Point(lon=-179.999, lat=0),
    ]
    geometry = process_geometry(ParsedKML("test", points, "clampToGround"), config)
    samples = sample_geometry(geometry, config)
    assert geometry.distance < 300
    assert all(any(s.lon == p.lon and s.lat == p.lat for s in samples) for p in points)
    assert len(samples) > len(points)


def test_kml_source_sequence(kml_bytes, config):
    parsed = parse_kml(kml_bytes, config)
    assert parsed.name == "Test loop"
    assert parsed.altitude_mode == "absolute"
    assert len(parsed.points) == 6
    assert parsed.points[1] == parsed.points[3]
    assert parsed.points[0].lon == 28.166780
    assert parsed.points[0].lat == 59.582723
    assert parsed.points[0].altitude == 100
    geometry = process_geometry(parsed, config)
    assert len(parsed.points) == 6
    assert geometry.metadata.adjacent_duplicate_count == 1
    assert geometry.metadata.has_repeated_sections
    assert geometry.metadata.is_closed
    assert geometry.distance > 0


@pytest.mark.parametrize(
    "coordinates,code",
    [
        ("", "INSUFFICIENT_POINTS"),
        ("0,0 0,0", "INSUFFICIENT_POINTS"),
        ("181,0 0,1", "INVALID_COORDINATES"),
        ("0,91 0,1", "INVALID_COORDINATES"),
        ("NaN,0 0,1", "INVALID_COORDINATES"),
        ("0,0,inf 0,1", "INVALID_COORDINATES"),
        ("x,0 0,1", "INVALID_COORDINATES"),
        ("0,0,1,2 0,1", "INVALID_COORDINATES"),
    ],
)
def test_invalid_coordinates(coordinates, code, config):
    content = f'<kml xmlns="http://www.opengis.net/kml/2.2"><LineString><coordinates>{coordinates}</coordinates></LineString></kml>'.encode()
    with pytest.raises(ProcessingError) as error:
        parse_kml(content, config)
    assert error.value.code == code


@pytest.mark.parametrize(
    "content,code",
    [
        (b"not xml", "INVALID_KML"),
        (
            b'<kml xmlns="http://www.opengis.net/kml/2.2"><LineString/><LineString/></kml>',
            "UNSUPPORTED_GEOMETRY",
        ),
        (b'<kml xmlns="http://www.opengis.net/kml/2.2"><Point/></kml>', "UNSUPPORTED_GEOMETRY"),
        (b'<!DOCTYPE kml [<!ENTITY x SYSTEM "file:///etc/passwd">]><kml>&x;</kml>', "INVALID_KML"),
        (b"<kml><LineString/></kml>", "INVALID_KML"),
    ],
)
def test_invalid_xml(content, code, config):
    with pytest.raises(ProcessingError) as error:
        parse_kml(content, config)
    assert error.value.code == code


def test_smoothing_steep_ramp_and_short_hill():
    assert smooth_elevations([0, 50, 100, 150, 200], 3) == [0, 50, 100, 150, 200]
    assert smooth_elevations([100, 150, 120], 1) == [100, 150, 120]
    assert smooth_elevations([100, 150, 120], 3) == [100, 120, 120]
    assert smooth_elevations([100, None, 150, 120], 3) == [100, None, 150, 120]


def test_raw_separate_and_missing(config):
    samples = profile([0, 30, 60], [0, 0, 0])
    config.smoothing_window = 3
    result = build_elevation_profile(samples, [100, 150, 120], config)
    assert result[1].raw_elevation_m == 150
    assert result[1].elevation_m == 120
    with pytest.raises(ProcessingError):
        calculate_metrics(profile([0, 30, 60], [100, None, 120]), config)


def test_zero_length_and_anomaly(config):
    metrics, segments = calculate_metrics(profile([0, 0, 100], [100, 100, 100]), config)
    assert len(segments) == 1
    assert metrics.distance3d_m == 100
    with pytest.raises(ProcessingError):
        calculate_metrics(profile([0, 0, 100], [100, 101, 100]), config)
    with pytest.raises(ProcessingError):
        build_elevation_profile(profile([0, 30], [0, 0]), [100, float("nan")], config)


def test_sampling_limit(config, kml_bytes):
    config.max_sample_points = 2
    geometry = process_geometry(parse_kml(kml_bytes, config), config)
    with pytest.raises(ProcessingError) as error:
        sample_geometry(geometry, config)
    assert error.value.code == "SAMPLING_LIMIT_EXCEEDED"


def test_original_kuzemkino(config):
    content = Path(__file__).with_name("fixtures").joinpath("kuzemkino.kml").read_bytes()
    parsed = parse_kml(content, config)
    assert parsed.name == "Трек_КУЗЕМ08-07 234350"
    assert len(parsed.points) == 191
    assert parsed.points[4] == parsed.points[6]
    geometry = process_geometry(parsed, config)
    assert geometry.metadata.is_closed
    assert geometry.metadata.has_repeated_sections
    assert geometry.distance == pytest.approx(12743.092684, abs=0.001)
    samples = sample_geometry(geometry, config)
    assert len(samples) == 615
    assert samples[-1].distance_m == pytest.approx(geometry.distance)


@pytest.mark.parametrize("step", [15, 30, 60])
def test_sampling_step_on_constant_ascent(config, step):
    config.sampling_step_m = step
    end = Geodesic.WGS84.Direct(59, 28, 90, 1000)
    parsed = ParsedKML(
        "ascent", [Point(lat=59, lon=28), Point(lat=end["lat2"], lon=end["lon2"])], "clampToGround"
    )
    geometry = process_geometry(parsed, config)
    samples = sample_geometry(geometry, config)
    elevations = [point.distance_m * 0.1 for point in samples]
    calculated, _ = calculate_metrics(build_elevation_profile(samples, elevations, config), config)
    assert calculated.distance3d_m == pytest.approx(math.hypot(1000, 100), abs=1e-5)
    assert calculated.elevation_gain_m == pytest.approx(100, abs=1e-5)


def test_shared_dotenv(tmp_path):
    from v_pohod.core.config import Settings
    from v_pohod.processing.config import ProcessingSettings

    env_file = tmp_path / ".env"
    env_file.write_text("APP_NAME=test\nRP_SAMPLING_STEP_M=60\n")
    assert Settings(_env_file=env_file).app_name == "test"
    assert ProcessingSettings(_env_file=env_file).sampling_step_m == 60
