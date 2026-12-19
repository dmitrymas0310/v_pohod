from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from collections import Counter
from datetime import date

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from v_pohod.capability.service import commit, now, profile_view, require_profile
from v_pohod.matching.config import rules
from v_pohod.matching.engine import evaluate, factor, rank_results
from v_pohod.matching.schemas import (
    MatchingOptions,
    MatchResponse,
    MatchResult,
    ObstacleReviewRequest,
    RouteRequirements,
)
from v_pohod.models.capability import CapabilityProfile
from v_pohod.models.matching import MatchingRouteRequirements, ObstacleReview, UserMatchingOptions
from v_pohod.models.osm import EnrichmentRun, EnrichmentState
from v_pohod.models.processed_route import ProcessedRoute

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_metrics = Counter()


def metrics():
    with _lock:
        return dict(_metrics)


def options_view(db: Session, user_id: str):
    require_profile(db, user_id)
    row = db.get(UserMatchingOptions, user_id)
    return {
        "optionsVersion": row.version if row else 0,
        "options": row.data if row else MatchingOptions().model_dump(mode="json", by_alias=True),
    }


def save_options(db: Session, user_id: str, data: MatchingOptions):
    require_profile(db, user_id)
    row = db.get(UserMatchingOptions, user_id)
    if row is None:
        row = UserMatchingOptions(user_id=user_id, version=1)
        db.add(row)
    row.data = data.model_dump(mode="json", by_alias=True)
    row.updated_at = now()
    commit(db)
    return options_view(db, user_id)


def requirements_view(db: Session, route_id: str):
    if db.get(ProcessedRoute, route_id) is None:
        raise HTTPException(404, "Маршрут не найден.")
    row = db.get(MatchingRouteRequirements, route_id)
    return {
        "requirementsVersion": row.version if row else 0,
        "requirements": row.data
        if row
        else RouteRequirements().model_dump(mode="json", by_alias=True),
        "osmObstacles": obstacle_review_view(db, route_id) if rules.osm_obstacles_enabled else [],
    }


def obstacle_fingerprint(osm, obstacle):
    snapshot = {
        "obstacle": obstacle,
        "occurrences": [o for o in osm.occurrences if o["obstacleId"] == obstacle["id"]],
    }
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def published_osm(db, route_id):
    state = db.get(EnrichmentState, route_id)
    return (
        db.get(EnrichmentRun, state.published_run_id) if state and state.published_run_id else None
    )


def current_obstacle_review(osm, obstacle, rows, today):
    fingerprint = obstacle_fingerprint(osm, obstacle)
    matching = [
        r
        for r in rows
        if r.obstacle_id == obstacle["id"]
        and r.osm_version == osm.version
        and r.fingerprint == fingerprint
    ]
    latest = max(matching, key=lambda r: r.id) if matching else None
    if (
        latest
        and 0
        <= (today - date.fromisoformat(latest.data["reviewedAt"])).days
        <= rules.route_review_max_age_days
    ):
        return latest
    return None


def obstacle_review_view(db, route_id):
    osm = published_osm(db, route_id)
    if not osm:
        return []
    rows = db.scalars(
        select(ObstacleReview)
        .where(ObstacleReview.route_id == route_id)
        .order_by(ObstacleReview.id)
    ).all()
    occurrence_ids = {o["obstacleId"] for o in osm.occurrences}
    output = []
    for obstacle in osm.obstacles:
        if obstacle["id"] not in occurrence_ids or obstacle["verificationStatus"] == "REJECTED":
            continue
        fingerprint = obstacle_fingerprint(osm, obstacle)
        history = [r for r in rows if r.obstacle_id == obstacle["id"]]
        review = current_obstacle_review(osm, obstacle, history, date.today())
        output.append(
            {
                "obstacle": obstacle,
                "osmVersion": osm.version,
                "fingerprint": fingerprint,
                "review": review.data if review else None,
                "history": [
                    {
                        "id": r.id,
                        "osmVersion": r.osm_version,
                        "createdAt": r.created_at.isoformat(),
                        **r.data,
                    }
                    for r in history
                ],
            }
        )
    return output


def save_obstacle_review(db, route_id, data: ObstacleReviewRequest):
    if not rules.osm_obstacles_enabled:
        raise HTTPException(410, "Проверка препятствий OSM отключена в MVP.")
    if db.get(ProcessedRoute, route_id) is None:
        raise HTTPException(404, "Маршрут не найден.")
    candidates = obstacle_review_view(db, route_id)
    candidate = next((o for o in candidates if o["obstacle"]["id"] == data.obstacle_id), None)
    if not candidate:
        raise HTTPException(404, "Препятствие не найдено в опубликованном результате OSM.")
    if candidate["osmVersion"] != data.osm_version or candidate["fingerprint"] != data.fingerprint:
        raise HTTPException(
            409, "Данные OSM изменились. Обновите страницу и проверьте объект заново."
        )
    db.add(
        ObstacleReview(
            route_id=route_id,
            obstacle_id=data.obstacle_id,
            osm_version=data.osm_version,
            fingerprint=data.fingerprint,
            data=data.model_dump(mode="json", by_alias=True),
            created_at=now(),
        )
    )
    commit(db)
    return {"osmObstacles": obstacle_review_view(db, route_id)}


def save_requirements(db: Session, route_id: str, data: RouteRequirements):
    requirements_view(db, route_id)
    row = db.get(MatchingRouteRequirements, route_id)
    if row is None:
        row = MatchingRouteRequirements(route_id=route_id, version=1)
        db.add(row)
    row.data = data.model_dump(mode="json", by_alias=True)
    row.updated_at = now()
    commit(db)
    return requirements_view(db, route_id)


def normalized_route(route, metadata, osm, reviews=(), today=None):
    today = today or date.today()
    demand = RouteRequirements.model_validate(metadata.data if metadata else {}).model_dump(
        mode="json", by_alias=True
    )
    raw = route.profile.get("metrics", {})

    def number(key, divisor=1):
        value = raw.get(key)
        if value is None:
            return None
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Invalid route metric " + key)
        return value / divisor

    demand.update(
        {
            "routeId": route.id,
            "name": route.name,
            "distanceKm": number("distance2dM", 1000),
            "elevationGainM": number("elevationGainM"),
            "estimatedDurationH": number("estimatedTotalTimeMin", 60),
            "candidateObstacles": [],
            "warnings": [],
        }
    )
    if route.status not in ("READY", "PARTIALLY_PROCESSED"):
        demand["routeStatus"] = "UNKNOWN"
        demand["warnings"].append("ROUTE_PROCESSING_NOT_COMPLETE")
    if route.status == "PARTIALLY_PROCESSED":
        demand["warnings"].append("ROUTE_METRICS_INCOMPLETE")
    if not demand["sourceNote"].strip():
        demand["warnings"].append("ROUTE_SOURCE_NOT_DOCUMENTED")
    if osm and rules.osm_obstacles_enabled:
        occurrences = {item["obstacleId"] for item in osm.occurrences}
        mapping = {
            "FORD": "FORD",
            "SCREE": "ROCKY",
            "ROCK": "ROCKY",
            "STEPS": "STEPS",
            "GATE": "GATE",
            "FENCE": "FENCE",
            "WETLAND": "WETLAND",
        }
        candidates = set()
        confirmed = set(demand["technicalObstacles"] or [])
        applied_reviews = []
        for obstacle in osm.obstacles:
            if obstacle["id"] not in occurrences or obstacle["verificationStatus"] == "REJECTED":
                continue
            kind = mapping.get(obstacle["type"])
            if obstacle["type"] == "UNKNOWN_WATER_CROSSING":
                kind = "FORD"
            if kind:
                review = current_obstacle_review(osm, obstacle, reviews, today)
                if review:
                    applied_reviews.append(review.id)
                    if review.data["decision"] == "REJECTED":
                        continue
                    if review.data["decision"] == "CONFIRMED":
                        confirmed.add(kind)
                        continue
                    candidates.add(kind)
                    continue
                if (
                    obstacle["verificationStatus"] == "VERIFIED"
                    and obstacle["type"] != "UNKNOWN_WATER_CROSSING"
                ):
                    confirmed.add(kind)
                else:
                    candidates.add(kind)
        demand["confirmedObstacles"] = sorted(confirmed)
        if demand["technicalObstacles"] is not None:
            demand["technicalObstacles"] = sorted(confirmed)
        demand["candidateObstacles"] = sorted(candidates)
        if candidates:
            demand["warnings"].append("UNVERIFIED_OSM_OBSTACLES")
    if not rules.osm_obstacles_enabled:
        demand["technicalObstacles"] = []
        demand["confirmedObstacles"] = []
        demand["warnings"].append("OBSTACLE_ASSESSMENT_DISABLED")
    fingerprint = hashlib.sha256(json.dumps(route.profile, sort_keys=True).encode()).hexdigest()
    demand["dataVersion"] = {
        "processingToken": route.run_token,
        "processingProfileHash": fingerprint,
        "requirementsVersion": metadata.version if metadata else 0,
        "osmPublishedVersion": osm.version if osm else None,
        "durationKind": "ESTIMATED_TOTAL_WALKING_TIME",
        "obstacleReviewIds": applied_reviews if osm and rules.osm_obstacles_enabled else [],
        "osmObstaclesEnabled": rules.osm_obstacles_enabled,
    }
    return demand


def match_routes(db: Session, user_id: str, route_ids: list[str], override=None, today=None):
    start = time.perf_counter()
    today = today or date.today()
    profile = profile_view(db, require_profile(db, user_id), today)
    saved_options = options_view(db, user_id)
    options = override or MatchingOptions.model_validate(saved_options["options"])
    if not rules.osm_obstacles_enabled:
        options = options.model_copy(deep=True)
        options.constraints.excluded_obstacles = []
    ids = sorted(set(route_ids))
    routes = {r.id: r for r in db.scalars(select(ProcessedRoute).where(ProcessedRoute.id.in_(ids)))}
    metadata = {
        r.route_id: r
        for r in db.scalars(
            select(MatchingRouteRequirements).where(MatchingRouteRequirements.route_id.in_(ids))
        )
    }
    states = db.scalars(select(EnrichmentState).where(EnrichmentState.route_id.in_(ids))).all()
    published_ids = [s.published_run_id for s in states if s.published_run_id]
    osm = {
        r.route_id: r
        for r in db.scalars(select(EnrichmentRun).where(EnrichmentRun.id.in_(published_ids)))
    }
    prepared, results = {}, []
    route_reviews = {}
    for review in db.scalars(select(ObstacleReview).where(ObstacleReview.route_id.in_(ids))):
        route_reviews.setdefault(review.route_id, []).append(review)
    errors = 0
    for route_id in ids:
        try:
            if route_id not in routes:
                raise LookupError("Route not found")
            prepared[route_id] = normalized_route(
                routes[route_id],
                metadata.get(route_id),
                osm.get(route_id),
                route_reviews.get(route_id, ()),
                today,
            )
            results.append(evaluate(prepared[route_id], profile, options, today))
        except (ValueError, TypeError, KeyError, LookupError) as exc:
            errors += 1
            code = (
                "ROUTE_NOT_FOUND"
                if isinstance(exc, LookupError) and route_id not in routes
                else "INVALID_ROUTE_DATA"
            )
            logger.warning("Matching route rejected: %s", code)
            results.append(
                MatchResult(
                    route_id=route_id,
                    route_name=routes[route_id].name if route_id in routes else "",
                    eligibility_status="NEEDS_VERIFICATION",
                    match_status="INSUFFICIENT_DATA",
                    confidence_reasons=[code],
                    warnings=[code],
                    explanation_factors=[factor(code)],
                )
            )
    results, recommended = rank_results(results, prepared, options)
    current_profile_version = db.scalar(
        select(CapabilityProfile.version).where(CapabilityProfile.user_id == user_id)
    )
    current_options_version = (
        db.scalar(select(UserMatchingOptions.version).where(UserMatchingOptions.user_id == user_id))
        or 0
    )
    if current_profile_version != profile["profileVersion"] or (
        override is None and current_options_version != saved_options["optionsVersion"]
    ):
        raise HTTPException(
            409, "Профиль или ограничения изменились во время оценки. Повторите запрос."
        )
    elapsed = time.perf_counter() - start
    with _lock:
        _metrics["requests"] += 1
        _metrics["routesEvaluated"] += len(ids)
        _metrics["routeErrors"] += errors
        _metrics["totalDurationSeconds"] += elapsed
        _metrics["maxDurationSeconds"] = max(_metrics["maxDurationSeconds"], elapsed)
        for item in results:
            _metrics["status_" + item.match_status] += 1
    logger.info(
        "Matching completed: routes=%d errors=%d duration_ms=%.2f", len(ids), errors, elapsed * 1000
    )
    return MatchResponse(
        user_id=user_id,
        matching_version=rules.matching_version,
        rules_hash=rules.fingerprint(),
        profile_version=profile["profileVersion"],
        options_version=saved_options["optionsVersion"],
        options_hash=hashlib.sha256(
            json.dumps(options.model_dump(mode="json", by_alias=True), sort_keys=True).encode()
        ).hexdigest(),
        evaluated_at=today,
        results=results,
        recommended_route_ids=recommended,
    )
