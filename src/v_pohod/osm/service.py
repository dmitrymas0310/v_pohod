from __future__ import annotations

import logging
import time
from datetime import timedelta, timezone
from uuid import uuid4

from sqlalchemy import or_, update

from v_pohod.models.osm import EnrichmentRun, EnrichmentState
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.osm.config import OSMSettings
from v_pohod.osm.matching import (
    ValhallaProvider,
    match_in_batches,
    matching_samples,
    unmatched_segments,
)
from v_pohod.osm.obstacles import ObstacleDetector
from v_pohod.osm.provider import OverpassProvider
from v_pohod.osm.quality import validate_quality
from v_pohod.osm.schemas import OSMError
from v_pohod.osm.surfaces import SurfaceAnalyzer
from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.geometry import process_geometry
from v_pohod.processing.kml import ParsedKML
from v_pohod.processing.schemas import Point
from v_pohod.processing.service import OwnershipLost
from v_pohod.repositories.processed_routes import utcnow

logger = logging.getLogger(__name__)


def enrich_route(run_id, token, sessions, osm_provider=None, matching_provider=None):
    started = time.monotonic()
    with sessions() as db:
        run = db.get(EnrichmentRun, run_id)
        if not run or run.token != token:
            return
        route_id, version, config = run.route_id, run.version, OSMSettings(**run.config)
        state = db.get(EnrichmentState, route_id)
        if not state or state.current_run_id != run_id:
            return
        claimed = db.execute(
            update(EnrichmentState)
            .where(
                EnrichmentState.route_id == route_id,
                EnrichmentState.current_run_id == run_id,
                or_(
                    EnrichmentState.status == "PENDING",
                    (EnrichmentState.status == "RUNNING")
                    & (EnrichmentState.lease_until < utcnow()),
                ),
            )
            .values(
                status="RUNNING", lease_until=utcnow() + timedelta(seconds=config.lease_seconds)
            )
        )
        if not claimed.rowcount:
            db.rollback()
            return
        new_token = str(uuid4())
        run.token, run.status, run.step = new_token, "RUNNING", "GEOMETRY"
        db.commit()
        token = new_token
        route = db.get(ProcessedRoute, route_id)
        original = [Point.model_validate(p) for p in route.original_geometry]
        name, mode = route.name, route.altitude_mode
    notices, errors, summary = [], [], {}

    def save(step, terminal=None, publish=False, **values):
        with sessions() as db:
            claimed = db.execute(
                update(EnrichmentState)
                .where(
                    EnrichmentState.route_id == route_id,
                    EnrichmentState.current_run_id == run_id,
                    EnrichmentState.status == "RUNNING",
                )
                .values(
                    status=terminal or "RUNNING",
                    lease_until=None
                    if terminal
                    else utcnow() + timedelta(seconds=config.lease_seconds),
                    **({"published_run_id": run_id} if publish else {}),
                )
            )
            if not claimed.rowcount:
                db.rollback()
                raise OwnershipLost
            result = db.execute(
                update(EnrichmentRun)
                .where(
                    EnrichmentRun.id == run_id,
                    EnrichmentRun.token == token,
                )
                .values(
                    step=step,
                    status=terminal or "RUNNING",
                    warnings=sorted(set(notices)),
                    errors=errors,
                    processed_at=utcnow() if terminal else None,
                    **values,
                )
            )
            if not result.rowcount:
                db.rollback()
                raise OwnershipLost
            db.commit()
        logger.info(
            "routeId=%s enrichmentRunId=%s processingStep=%s processingDurationMs=%.0f osmObjectsCount=%s matchedDistanceM=%s unmatchedDistanceM=%s surfaceCoverage=%s obstaclesCount=%s warnings=%s errors=%s",
            route_id,
            run_id,
            step,
            (time.monotonic() - started) * 1000,
            summary.get("osmObjectsCount", 0),
            summary.get("mapMatching", {}).get("matchedDistanceM"),
            summary.get("mapMatching", {}).get("unmatchedDistanceM"),
            summary.get("surfaces", {}).get("coverage"),
            summary.get("obstacles", {}).get("totalUnique"),
            notices,
            errors,
        )

    step = "GEOMETRY"

    def heartbeat():
        save(step)

    try:
        geometry = process_geometry(
            ParsedKML(name, original, mode), ProcessingSettings(_env_file=None)
        )
        samples = matching_samples(geometry, config)
        segments = unmatched_segments(route_id, samples)
        summary = validate_quality(
            segments,
            SurfaceAnalyzer().analyze(segments, [], geometry.distance),
            [],
            [],
            geometry.distance,
            config,
            [],
        )
        save(
            "GEOMETRY",
            result=summary,
            segments=[s.model_dump(mode="json", by_alias=True) for s in segments],
        )
        step = "OSM_DATA_ACQUISITION"
        save(step)
        provider = osm_provider or OverpassProvider(config, sessions, heartbeat=heartbeat)
        objects, notices = provider.get_objects(original)
        summary["osmObjectsCount"] = len(objects)
        save(step, osm_objects=[o.model_dump(mode="json", by_alias=True) for o in objects])
        step = "MAP_MATCHING"
        save(step)
        matcher = matching_provider or ValhallaProvider(config, heartbeat=heartbeat)
        segments, raw_match, match_notices = match_in_batches(
            route_id, samples, objects, matcher, config
        )
        notices.extend(match_notices)
        errors.extend(
            {"code": code, "message": "Часть трека не удалось сопоставить с сетью."}
            for code in match_notices
        )
        save(
            step,
            matching_response=raw_match,
            segments=[s.model_dump(mode="json", by_alias=True) for s in segments],
        )
        step = "SURFACE_CLASSIFICATION"
        save(step)
        surfaces = SurfaceAnalyzer().analyze(segments, objects, geometry.distance)
        save(
            step,
            segments=[s.model_dump(mode="json", by_alias=True) for s in segments],
            osm_objects=[o.model_dump(mode="json", by_alias=True) for o in objects],
        )
        step = "OBSTACLE_DETECTION"
        save(step)
        obstacles, occurrences, obstacle_notices = (
            ObstacleDetector(config).detect(route_id, segments, objects)
            if config.obstacle_detection_enabled
            else ([], [], [])
        )
        notices.extend(obstacle_notices)
        save(
            step,
            obstacles=[o.model_dump(mode="json", by_alias=True) for o in obstacles],
            occurrences=[o.model_dump(mode="json", by_alias=True) for o in occurrences],
        )
        summary = validate_quality(
            segments, surfaces, obstacles, occurrences, geometry.distance, config, notices
        )
        notices = summary["warnings"]
        summary.update(
            status="COMPLETED" if summary["quality"]["osmDataStatus"] == "COMPLETE" else "PARTIAL",
            enrichmentVersion=version,
            algorithmVersion=config.algorithm_version,
            processedAt=utcnow().replace(tzinfo=timezone.utc).isoformat(),
            osmObjectsCount=len(objects),
            source={
                "name": "OpenStreetMap",
                "attribution": "© OpenStreetMap contributors",
                "license": "ODbL-1.0",
                "attributionUrl": "https://www.openstreetmap.org/copyright",
                "retrievedAt": sorted({o.retrieved_at.isoformat() for o in objects}),
                "dataVersions": sorted({o.data_version for o in objects if o.data_version})[:64],
                "dataVersionsTruncated": len({o.data_version for o in objects if o.data_version})
                > 64,
            },
        )
        if errors:
            summary["status"] = "FAILED"
            summary["quality"]["osmDataStatus"] = "FAILED"
            summary["quality"]["requiresReview"] = True
        save(
            "COMPLETE",
            terminal="FAILED" if errors else summary["status"],
            publish=not errors,
            result=summary,
        )
    except OwnershipLost:
        logger.info("routeId=%s enrichmentRunId=%s processingStep=OWNERSHIP_LOST", route_id, run_id)
    except Exception as exc:
        code = exc.code if isinstance(exc, OSMError) else "OSM_ENRICHMENT_FAILED"
        message = (
            exc.message if isinstance(exc, OSMError) else "Не удалось выполнить OSM-обогащение."
        )
        errors.append({"code": code, "message": message})
        notices.append(code)
        summary["status"] = "FAILED"
        summary["quality"] = {
            **summary.get("quality", {}),
            "osmDataStatus": "FAILED",
            "requiresReview": True,
        }
        logger.exception(
            "routeId=%s enrichmentRunId=%s processingStep=%s errorCode=%s",
            route_id,
            run_id,
            step,
            code,
        )
        try:
            save(step, terminal="FAILED", result=summary)
        except OwnershipLost:
            pass
