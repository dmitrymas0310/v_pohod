from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.processing.archive import parse_track
from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.geometry import process_geometry
from v_pohod.processing.schemas import (
    TERMINAL_STATUSES,
    ElevationMetadata,
    Processing,
    RouteProfile,
    Source,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_processed_route(
    db: Session,
    content: bytes,
    name: str,
    source: str,
    source_url: str,
    config: ProcessingSettings,
    filename: str = None,
) -> ProcessedRoute:
    parsed, source_format, archive_entry = parse_track(content, config, filename)
    geometry = process_geometry(parsed, config)
    route_id, token = str(uuid4()), str(uuid4())
    now = utcnow()
    profile = RouteProfile(
        route_id=route_id,
        name=name or parsed.name[:160] or f"Маршрут {source_format}",
        source=Source(
            format=source_format,
            archive_entry=archive_entry,
            name=source or None,
            source_url=source_url or None,
            uploaded_at=now.replace(tzinfo=timezone.utc),
        ),
        geometry=geometry.metadata,
        elevation=ElevationMetadata(
            source="OpenTopoData",
            dataset=config.dem_dataset,
            sampling_step_m=config.sampling_step_m,
            smoothing_window=config.smoothing_window,
            slope_baseline_m=config.slope_baseline_m,
        ),
        processing=Processing(
            algorithm_version=config.algorithm_version,
            warnings=geometry.warnings,
            parameters=config.model_dump(),
        ),
    )
    route = ProcessedRoute(
        id=route_id,
        name=profile.name,
        original_file=content,
        original_geometry=[point.model_dump() for point in parsed.points],
        altitude_mode=parsed.altitude_mode,
        uploaded_at=now,
        status="PENDING",
        current_step="QUEUED",
        run_token=token,
        lease_until=now + timedelta(seconds=config.lease_seconds),
        profile=profile.model_dump(mode="json", by_alias=True),
        elevation_profile=[],
        segments=[],
    )
    db.add(route)
    db.commit()
    db.refresh(route)
    return route


def get_processed_route(db: Session, route_id: str) -> ProcessedRoute:
    return db.get(ProcessedRoute, route_id)


def enqueue_reprocessing(db: Session, route: ProcessedRoute, config: ProcessingSettings) -> str:
    now = utcnow()
    token = str(uuid4())
    profile = RouteProfile.model_validate(route.profile)
    profile.metrics = type(profile.metrics)()
    profile.elevation = ElevationMetadata(
        source="OpenTopoData",
        dataset=config.dem_dataset,
        sampling_step_m=config.sampling_step_m,
        smoothing_window=config.smoothing_window,
        slope_baseline_m=config.slope_baseline_m,
    )
    profile.processing = Processing(
        algorithm_version=config.algorithm_version, parameters=config.model_dump()
    )
    result = db.execute(
        update(ProcessedRoute)
        .where(
            ProcessedRoute.id == route.id,
            or_(ProcessedRoute.status.in_(TERMINAL_STATUSES), ProcessedRoute.lease_until < now),
        )
        .values(
            status="PENDING",
            current_step="QUEUED",
            run_token=token,
            lease_until=now + timedelta(seconds=config.lease_seconds),
            profile=profile.model_dump(mode="json", by_alias=True),
            elevation_profile=[],
            segments=[],
        )
    )
    db.commit()
    if not result.rowcount:
        return route.run_token
    return token


def recoverable_jobs(db: Session) -> list[tuple[str, str]]:
    return list(
        db.execute(
            select(ProcessedRoute.id, ProcessedRoute.run_token).where(
                or_(
                    ProcessedRoute.status == "PENDING",
                    (
                        ~ProcessedRoute.status.in_(TERMINAL_STATUSES)
                        & (ProcessedRoute.lease_until < utcnow())
                    ),
                ),
            )
        ).all()
    )
