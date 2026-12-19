from __future__ import annotations

import math

from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.schemas import ElevationSample, Metrics, Segment


def tobler_speed_kmh(slope: float, config: ProcessingSettings) -> float:
    return config.tobler_base_speed_kmh * math.exp(
        -config.tobler_decay * abs(slope + config.tobler_offset)
    )


def slope_spans(profile: list[ElevationSample], baseline: float) -> list[tuple[float, float]]:
    """Use a minimum horizontal baseline for summary slopes, retaining a final short tail."""
    spans = []
    start = profile[0]
    for index, end in enumerate(profile[1:], 1):
        length = end.distance_m - start.distance_m
        if length >= baseline or index == len(profile) - 1:
            if length > 0:
                spans.append((length, end.elevation_m - start.elevation_m))
            start = end
    return spans


def calculate_metrics(
    profile: list[ElevationSample],
    config: ProcessingSettings,
) -> tuple[Metrics, list[Segment]]:
    if len(profile) < 2 or any(p.elevation_m is None for p in profile):
        raise ProcessingError("ELEVATION_DATA_MISSING", "Не все высоты известны.")
    segments = []
    distances3d, gains, losses = [], [], []
    for a, b in zip(profile, profile[1:]):
        length = b.distance_m - a.distance_m
        delta = b.elevation_m - a.elevation_m
        if length < 0 or not math.isfinite(length):
            raise ProcessingError("INVALID_ELEVATION_PROFILE", "Неверный порядок точек профиля.")
        if length == 0:
            if delta != 0:
                raise ProcessingError("INVALID_ELEVATION_PROFILE", "Вертикальный разрыв профиля.")
            continue
        slope = delta / length
        if abs(slope) > config.max_abs_slope:
            raise ProcessingError("INVALID_ELEVATION_PROFILE", "Аномально крутой участок профиля.")
        speed = tobler_speed_kmh(slope, config)
        if speed <= 0 or not math.isfinite(speed):
            raise ProcessingError("METRICS_CALCULATION_FAILED", "Не удалось рассчитать скорость.")
        segments.append(
            Segment(
                start_distance_m=a.distance_m,
                end_distance_m=b.distance_m,
                distance2d_m=length,
                delta_elevation_m=delta,
                slope=slope,
                slope_pct=slope * 100,
                speed_kmh=speed,
                moving_time_min=length / 1000 / speed * 60,
            )
        )
        distances3d.append(math.hypot(length, delta))
        gains.append(max(0, delta))
        losses.append(max(0, -delta))
    spans = slope_spans(profile, config.slope_baseline_m)
    ascent = [(length, delta) for length, delta in spans if delta > 0]
    descent = [(length, delta) for length, delta in spans if delta < 0]
    moving_time = math.fsum(segment.moving_time_min for segment in segments)
    gain, loss = math.fsum(gains), math.fsum(losses)
    distance2d = profile[-1].distance_m - profile[0].distance_m
    distance3d = math.fsum(distances3d)
    if distance3d + 1e-6 < distance2d or not math.isclose(
        gain - loss, profile[-1].elevation_m - profile[0].elevation_m, abs_tol=1e-6
    ):
        raise ProcessingError("METRICS_CALCULATION_FAILED", "Нарушен инвариант расчёта.")
    metrics = Metrics(
        distance2d_m=distance2d,
        distance3d_m=distance3d,
        elevation_gain_m=gain,
        elevation_loss_m=loss,
        max_ascent_slope_pct=max((delta / length * 100 for length, delta in ascent), default=0),
        max_descent_slope_pct=min((delta / length * 100 for length, delta in descent), default=0),
        average_ascent_slope_pct=(
            math.fsum(d for _, d in ascent) / math.fsum(s for s, _ in ascent) * 100
        )
        if ascent
        else 0,
        average_descent_slope_pct=(
            math.fsum(d for _, d in descent) / math.fsum(s for s, _ in descent) * 100
        )
        if descent
        else 0,
        estimated_moving_time_min=moving_time,
        estimated_total_time_min=moving_time * config.rest_coefficient,
    )
    if any(not math.isfinite(value) for value in metrics.model_dump().values()):
        raise ProcessingError("METRICS_CALCULATION_FAILED", "Неконечный результат расчёта.")
    return metrics, segments
