from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy.orm import Session

from v_pohod.capability import service
from v_pohod.capability.schemas import CompletionInput, Questionnaire, UserCapabilityProfile
from v_pohod.db.session import get_db

router = APIRouter(prefix="/api/v1/users/{user_id}", tags=["capability-profiling"])
UserId = Annotated[str, Path(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")]


@router.post("/capability-profile", status_code=201, response_model=UserCapabilityProfile)
def create_profile(user_id: UserId, data: Questionnaire, db: Session = Depends(get_db)):
    return service.save_questionnaire(db, user_id, data, create=True)


@router.get("/capability-profile", response_model=UserCapabilityProfile)
def get_profile(user_id: UserId, db: Session = Depends(get_db)):
    return service.profile_view(db, service.require_profile(db, user_id))


@router.put("/questionnaire", response_model=UserCapabilityProfile)
def update_questionnaire(user_id: UserId, data: Questionnaire, db: Session = Depends(get_db)):
    return service.save_questionnaire(db, user_id, data)


@router.post("/capability-profile/recalculate", response_model=UserCapabilityProfile)
def recalculate_profile(user_id: UserId, db: Session = Depends(get_db)):
    profile = service.require_profile(db, user_id)
    service.bump(profile)
    service.commit(db)
    return service.profile_view(db, profile)


@router.get("/completions")
def completion_history(user_id: UserId, db: Session = Depends(get_db)):
    return service.history(db, user_id)


@router.post("/completions", status_code=201)
def register_completion(
    user_id: UserId, data: CompletionInput, response: Response, db: Session = Depends(get_db)
):
    result, created = service.register_completion(db, user_id, data)
    if not created:
        response.status_code = 200
    return result


@router.put("/completions/{completion_id}")
def update_completion(
    user_id: UserId, completion_id: UUID, data: CompletionInput, db: Session = Depends(get_db)
):
    return service.update_completion(db, user_id, str(completion_id), data)


@router.delete("/completions/{completion_id}", status_code=204)
def delete_completion(user_id: UserId, completion_id: UUID, db: Session = Depends(get_db)):
    service.delete_completion(db, user_id, str(completion_id))
    return Response(status_code=204)
