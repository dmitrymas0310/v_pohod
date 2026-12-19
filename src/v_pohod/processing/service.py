from __future__ import annotations

import logging
import time
from datetime import timedelta, timezone
from typing import Callable, Optional
from uuid import uuid4

from sqlalchemy import or_, update

from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.elevation import (
    ElevationProvider,
    OpenTopoDataProvider,
    build_elevation_profile,
)
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.geometry import process_geometry, sample_geometry
from v_pohod.processing.kml import ParsedKML
from v_pohod.processing.metrics import calculate_metrics
from v_pohod.processing.schemas import Point, RouteProfile, Warning
from v_pohod.repositories.processed_routes import utcnow

logger = logging.getLogger(__name__)


class OwnershipLost(Exception):
    pass


def process_route(
    route_id: str,
    token: str,
    session_factory: Callable,
    provider: Optional[ElevationProvider] = None,
) -> None:
    start = time.monotonic()
    with session_factory() as db:
        route = db.get(ProcessedRoute, route_id)
        if route is None:
            return
        profile = RouteProfile.model_validate(route.profile)
        config = ProcessingSettings(**profile.processing.parameters)
        now = utcnow()
        execution_token = str(uuid4())
        claimed = db.execute(
            update(ProcessedRoute)
            .where(
                ProcessedRoute.id == route_id,
                ProcessedRoute.run_token == token,
                or_(ProcessedRoute.status == "PENDING", ProcessedRoute.lease_until < now),
            )
            .values(
                status="PARSING",
                current_step="GEOMETRY",
                run_token=execution_token,
                elevation_profile=[],
                segments=[],
                lease_until=now + timedelta(seconds=config.lease_seconds),
            )
        )
        db.commit()
        if not claimed.rowcount:
            return
        token = execution_token
        original = [Point.model_validate(point) for point in route.original_geometry]
        altitude_mode = route.altitude_mode

    def save(status: str, step: str, **values):
        profile.processing.status = status
        profile.processing.current_step = step
        terminal = status in ("READY", "PARTIALLY_PROCESSED", "FAILED")
        if terminal:
            profile.processing.processed_at = utcnow().replace(tzinfo=timezone.utc)
        with session_factory() as db:
            result = db.execute(
                update(ProcessedRoute)
                .where(
                    ProcessedRoute.id == route_id,
                    ProcessedRoute.run_token == token,
                    ~ProcessedRoute.status.in_(("READY", "PARTIALLY_PROCESSED", "FAILED")),
                )
                .values(
                    status=status,
                    current_step=step,
                    profile=profile.model_dump(mode="json", by_alias=True),
                    lease_until=None
                    if terminal
                    else utcnow() + timedelta(seconds=config.lease_seconds),
                    **values,
                )
            )
            db.commit()
            if not result.rowcount:
                raise OwnershipLost
        logger.info(
            "routeId=%s processingStep=%s errorCode=%s errorMessage=%s durationMs=%.0f",
            route_id,
            step,
            profile.processing.error_code or "-",
            status,
            (time.monotonic() - start) * 1000,
        )

    def heartbeat():
        save(profile.processing.status, profile.processing.current_step)

    try:
        save("PARSING", "GEOMETRY")
        geometry = process_geometry(ParsedKML(profile.name, original, altitude_mode), config)
        profile.geometry = geometry.metadata
        profile.processing.warnings = geometry.warnings
        profile.metrics.distance2d_m = geometry.distance
        save("GEOMETRY_PROCESSED", "GEOMETRY")
        samples = sample_geometry(geometry, config)
        profile.elevation.sample_count = len(samples)
        selected_provider = provider or OpenTopoDataProvider(config, heartbeat=heartbeat)
        profile.elevation.source = selected_provider.source
        profile.elevation.dataset = selected_provider.dataset
        if selected_provider.source == "OpenTopoData":
            profile.processing.warnings.append(
                Warning(
                    code="DEM_VERSION_UNPINNED",
                    message="Публичный DEM не предоставляет версию данных.",
                )
            )
        save("ELEVATION_ENRICHING", "ELEVATION")
        raw = selected_provider.get_elevations(samples)
        datasets = getattr(selected_provider, "sample_datasets", None)
        if datasets is None:
            datasets = [selected_provider.dataset if value is not None else None for value in raw]
        if len(datasets) != len(samples):
            raise ProcessingError("INVALID_ELEVATION_PROFILE", "Неверное число источников высоты.")
        samples = [
            sample.model_copy(update={"elevation_dataset": dataset})
            for sample, dataset in zip(samples, datasets)
        ]
        profile.elevation.datasets_used = sorted({dataset for dataset in datasets if dataset})
        profile.elevation.fallback_sample_count = sum(
            dataset is not None and dataset != selected_provider.dataset for dataset in datasets
        )
        if profile.elevation.datasets_used:
            profile.elevation.dataset = ",".join(profile.elevation.datasets_used)
        if profile.elevation.fallback_sample_count:
            profile.processing.warnings.append(
                Warning(
                    code="DEM_FALLBACK_USED",
                    message=f"Резервный DEM использован для {profile.elevation.fallback_sample_count} точек.",
                )
            )
        if len(profile.elevation.datasets_used) > 1:
            profile.processing.warnings.append(
                Warning(
                    code="MIXED_DEM_DATASETS",
                    message="Высоты получены из разных DEM; границы источников могут влиять на уклоны.",
                )
            )
        if getattr(selected_provider, "fallback_unavailable", False):
            profile.processing.warnings.append(
                Warning(
                    code="DEM_FALLBACK_UNAVAILABLE",
                    message="Часть запросов к резервному DEM не выполнена.",
                )
            )
        elevation_profile = build_elevation_profile(samples, raw, config)
        profile.elevation.missing_count = sum(value is None for value in raw)
        elevation_values = [
            point.model_dump(mode="json", by_alias=True) for point in elevation_profile
        ]
        if profile.elevation.missing_count:
            profile.processing.warnings.append(
                Warning(
                    code="ELEVATION_DATA_MISSING",
                    message="Часть высот отсутствует; зависимые метрики не рассчитаны.",
                )
            )
            save("PARTIALLY_PROCESSED", "ELEVATION", elevation_profile=elevation_values)
            return
        save("ELEVATION_PROCESSED", "ELEVATION", elevation_profile=elevation_values)
        save("METRICS_CALCULATING", "METRICS")
        profile.metrics, segments = calculate_metrics(elevation_profile, config)
        save(
            "READY",
            "COMPLETE",
            segments=[segment.model_dump(mode="json", by_alias=True) for segment in segments],
        )
    except OwnershipLost:
        logger.info("routeId=%s processingStep=OWNERSHIP_LOST", route_id)
    except Exception as exc:
        code = exc.code if isinstance(exc, ProcessingError) else "METRICS_CALCULATION_FAILED"
        message = exc.message if isinstance(exc, ProcessingError) else "Ошибка обработки маршрута."
        logger.exception(
            "routeId=%s processingStep=%s errorCode=%s errorMessage=%s durationMs=%.0f",
            route_id,
            profile.processing.current_step,
            code,
            message,
            (time.monotonic() - start) * 1000,
        )
        profile.processing.error_code = code
        profile.processing.warnings.append(Warning(code=code, message=message))
        try:
            save(
                "PARTIALLY_PROCESSED" if profile.metrics.distance2d_m is not None else "FAILED",
                profile.processing.current_step,
            )
        except OwnershipLost:
            pass
