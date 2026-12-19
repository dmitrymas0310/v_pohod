from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from v_pohod.api.capability import UserId
from v_pohod.db.session import get_db
from v_pohod.matching import service
from v_pohod.matching.config import rules
from v_pohod.matching.schemas import (
    MatchingOptions,
    MatchRequest,
    MatchResponse,
    ObstacleReviewRequest,
    RouteRequirements,
)

router = APIRouter(tags=["matching"])


@router.get("/api/v1/matching/rules")
def matching_rules():
    return {"rules": rules.model_dump(mode="json", by_alias=True), "rulesHash": rules.fingerprint()}


@router.get("/api/v1/matching/metrics")
def matching_metrics():
    return service.metrics()


@router.get("/api/v1/users/{user_id}/matching-options")
def get_options(user_id: UserId, db: Session = Depends(get_db)):
    return service.options_view(db, user_id)


@router.put("/api/v1/users/{user_id}/matching-options")
def put_options(user_id: UserId, data: MatchingOptions, db: Session = Depends(get_db)):
    return service.save_options(db, user_id, data)


@router.post("/api/v1/users/{user_id}/matches", response_model=MatchResponse)
def matches(user_id: UserId, data: MatchRequest, db: Session = Depends(get_db)):
    return service.match_routes(db, user_id, [str(r) for r in data.route_ids], data.options)


@router.get("/api/v1/routes/{route_id}/matching-requirements")
def get_requirements(route_id: UUID, db: Session = Depends(get_db)):
    return service.requirements_view(db, str(route_id))


@router.put("/api/v1/routes/{route_id}/matching-requirements")
def put_requirements(route_id: UUID, data: RouteRequirements, db: Session = Depends(get_db)):
    return service.save_requirements(db, str(route_id), data)


@router.post("/api/v1/routes/{route_id}/obstacle-reviews")
def review_obstacle(route_id: UUID, data: ObstacleReviewRequest, db: Session = Depends(get_db)):
    return service.save_obstacle_review(db, str(route_id), data)
