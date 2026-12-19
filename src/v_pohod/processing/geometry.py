from __future__ import annotations

import math
from dataclasses import dataclass

from geographiclib.geodesic import Geodesic

from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.kml import ParsedKML
from v_pohod.processing.schemas import ElevationSample, Geometry, Point, Warning


def distance_m(a: Point, b: Point) -> float:
    return Geodesic.WGS84.Inverse(a.lat, a.lon, b.lat, b.lon)["s12"]


@dataclass
class ProcessedGeometry:
    points: list[Point]
    lengths: list[float]
    distance: float
    metadata: Geometry
    warnings: list[Warning]


def process_geometry(parsed: ParsedKML, config: ProcessingSettings) -> ProcessedGeometry:
    points = [parsed.points[0]]
    duplicates = 0
    for point in parsed.points[1:]:
        if distance_m(points[-1], point) <= 1e-7:
            duplicates += 1
        else:
            points.append(point)
    if len(points) < 2:
        raise ProcessingError("INSUFFICIENT_POINTS", "Нужны минимум две различные точки.")
    lengths = [distance_m(a, b) for a, b in zip(points, points[1:])]
    seen = set()
    repeated = False
    for a, b in zip(points, points[1:]):
        edge = tuple(sorted(((a.lon, a.lat), (b.lon, b.lat))))
        repeated |= edge in seen
        seen.add(edge)
    warnings = []
    if duplicates:
        warnings.append(
            Warning(code="ADJACENT_DUPLICATES", message=f"Соседних повторов: {duplicates}.")
        )
    if any(length > config.gap_threshold_m for length in lengths):
        warnings.append(Warning(code="LARGE_GAPS", message="Есть большие разрывы между точками."))
    if repeated:
        warnings.append(Warning(code="REPEATED_SECTIONS", message="Повторные участки сохранены."))
    return ProcessedGeometry(
        points=points,
        lengths=lengths,
        distance=math.fsum(lengths),
        warnings=warnings,
        metadata=Geometry(
            is_closed=distance_m(points[0], points[-1]) <= config.closed_threshold_m,
            has_repeated_sections=repeated,
            start_point=[points[0].lon, points[0].lat],
            end_point=[points[-1].lon, points[-1].lat],
            altitude_mode=parsed.altitude_mode,
            original_point_count=len(parsed.points),
            calculation_point_count=len(points),
            adjacent_duplicate_count=duplicates,
        ),
    )


def sample_geometry(
    geometry: ProcessedGeometry, config: ProcessingSettings
) -> list[ElevationSample]:
    # Keep every original vertex, including short branches, in addition to regular samples.
    estimate = len(geometry.points) + math.ceil(geometry.distance / config.sampling_step_m)
    if estimate > config.max_sample_points:
        raise ProcessingError("SAMPLING_LIMIT_EXCEEDED", "Слишком много точек для выборки DEM.")
    first = geometry.points[0]
    samples = [ElevationSample(lon=first.lon, lat=first.lat, distance_m=0)]
    cumulative = 0.0
    next_sample = config.sampling_step_m
    for a, b, length in zip(geometry.points, geometry.points[1:], geometry.lengths):
        end = cumulative + length
        line = Geodesic.WGS84.InverseLine(a.lat, a.lon, b.lat, b.lon)
        while next_sample < end - 1e-7:
            if next_sample > cumulative + 1e-7:
                position = line.Position(next_sample - cumulative)
                samples.append(
                    ElevationSample(
                        lon=position["lon2"], lat=position["lat2"], distance_m=next_sample
                    )
                )
            next_sample += config.sampling_step_m
        samples.append(ElevationSample(lon=b.lon, lat=b.lat, distance_m=end))
        if next_sample <= end + 1e-7:
            next_sample += config.sampling_step_m
        cumulative = end
    return samples
