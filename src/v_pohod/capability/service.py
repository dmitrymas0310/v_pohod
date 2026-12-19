from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from v_pohod.capability.schemas import CompletionInput, Questionnaire, Range
from v_pohod.models.capability import CapabilityProfile, RouteCompletion
from v_pohod.models.processed_route import ProcessedRoute


class CapabilitySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CP_")
    high_completeness_min_observations: int = Field(default=3, ge=1)


settings = CapabilitySettings()
DISTANCES = {
    "UP_TO_5": (0, 5),
    "5_10": (5, 10),
    "10_15": (10, 15),
    "15_20": (15, 20),
    "OVER_20": (20, None),
}
DURATIONS = {"UP_TO_2": (0, 2), "2_4": (2, 4), "4_6": (4, 6), "6_8": (6, 8), "OVER_8": (8, None)}
ELEVATIONS = {
    "UP_TO_300": (0, 300),
    "300_600": (300, 600),
    "600_1000": (600, 1000),
    "OVER_1000": (1000, None),
}
BACKPACKS = {"UP_TO_5": (0, 5), "5_10": (5, 10), "10_15": (10, 15), "OVER_15": (15, None)}
DAYS = {"NONE": (0, 0), "2": (2, 2), "3_4": (3, 4), "5_PLUS": (5, None)}


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def range_value(table, key):
    values = table.get(key)
    return Range(min=values[0], max=values[1]).model_dump() if values else None


def subtract_months(value: date, months: int):
    year, month0 = divmod(value.year * 12 + value.month - 1 - months, 12)
    month = month0 + 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


def recency(completed_at: date, today: date):
    for months, label in ((3, "RECENT"), (12, "CURRENT"), (24, "HISTORICAL")):
        if completed_at >= subtract_months(today, months):
            return label
    return "OUTDATED"


def classification(feedback: dict):
    if feedback["completionStatus"] != "COMPLETED":
        return (
            "PHYSICAL_DIFFICULTY"
            if feedback["completionReason"] == "PHYSICAL_FATIGUE"
            else "INCONCLUSIVE"
        )
    return (
        "COMFORTABLE"
        if feedback["perceivedExertion"] <= 2
        else ("MODERATE" if feedback["perceivedExertion"] == 3 else "HIGH_LOAD")
    )


def require_profile(db: Session, user_id: str):
    profile = db.get(CapabilityProfile, user_id)
    if profile is None:
        raise HTTPException(404, "Профиль не найден.")
    return profile


def commit(db: Session):
    try:
        db.commit()
    except (StaleDataError, IntegrityError) as exc:
        db.rollback()
        raise HTTPException(409, "Профиль изменён параллельно. Повторите запрос.") from exc


def bump(profile):
    profile.version += 1
    profile.updated_at = now()


def save_questionnaire(db: Session, user_id: str, questionnaire: Questionnaire, create=False):
    profile = db.get(CapabilityProfile, user_id)
    if create and profile is not None:
        raise HTTPException(409, "Профиль уже существует.")
    data = questionnaire.model_dump(mode="json", by_alias=True)
    if create:
        profile = CapabilityProfile(
            user_id=user_id, version=1, questionnaire=data, created_at=now(), updated_at=now()
        )
        db.add(profile)
    else:
        profile = require_profile(db, user_id)
        profile.questionnaire = data
        bump(profile)
    commit(db)
    return profile_view(db, profile)


def route_snapshot(db: Session, route_id: str):
    route = db.get(ProcessedRoute, route_id)
    if route is None:
        raise HTTPException(404, "Маршрут не найден.")
    if route.status not in ("READY", "PARTIALLY_PROCESSED"):
        raise HTTPException(409, "Дождитесь расчёта параметров маршрута.")
    metrics = route.profile.get("metrics", {})
    distance = metrics.get("distance2dM")
    duration = metrics.get("estimatedMovingTimeMin")
    return route, {
        "distanceKm": distance / 1000 if distance is not None else None,
        "elevationGainM": metrics.get("elevationGainM"),
        "durationH": duration / 60 if duration is not None else None,
        "durationKind": "ESTIMATED_WALKING_TIME",
        "terrainTypes": [],
        "dataSource": "ROUTE_PROCESSING",
        "processingAlgorithmVersion": route.profile.get("processing", {}).get("algorithmVersion"),
        "processedAt": route.profile.get("processing", {}).get("processedAt"),
    }


def snapshots(db: Session, data: CompletionInput):
    route, planned = route_snapshot(db, str(data.route_id))
    actual = data.actual_metrics.model_dump(mode="json", by_alias=True)
    sources = {
        key: "USER_FEEDBACK" for key, value in actual.items() if value is not None and value != []
    }
    if data.actual_track_id is not None:
        _, track = route_snapshot(db, str(data.actual_track_id))
        for key in ("distanceKm", "elevationGainM"):
            if track[key] is not None:
                actual[key] = track[key]
                sources[key] = "USER_SUPPLIED_TRACK"
        actual["trackId"] = str(data.actual_track_id)
        actual["trackProcessing"] = track
    actual["fieldSources"] = sources
    actual["pathVerification"] = "UNVERIFIED"
    return route.name, planned, actual


def register_completion(db: Session, user_id: str, data: CompletionInput):
    profile = require_profile(db, user_id)
    request = data.model_dump(mode="json", by_alias=True)
    existing = db.scalar(
        select(RouteCompletion).where(
            RouteCompletion.user_id == user_id, RouteCompletion.event_id == str(data.event_id)
        )
    )
    if existing:
        if existing.original_request != request:
            raise HTTPException(409, "Этот eventId уже использован для другого события.")
        return completion_view(existing), False
    name, planned, actual = snapshots(db, data)
    row = RouteCompletion(
        id=str(uuid4()),
        user_id=user_id,
        event_id=str(data.event_id),
        original_request=request,
        feedback=request,
        planned_metrics=planned,
        actual_metrics=actual,
        route_name=name,
        created_at=now(),
        updated_at=now(),
        deleted=False,
    )
    db.add(row)
    bump(profile)
    commit(db)
    return completion_view(row), True


def require_completion(db: Session, user_id: str, completion_id: str):
    row = db.get(RouteCompletion, completion_id)
    if row is None or row.user_id != user_id or row.deleted:
        raise HTTPException(404, "Прохождение не найдено.")
    return row


def update_completion(db: Session, user_id: str, completion_id: str, data: CompletionInput):
    profile = require_profile(db, user_id)
    row = require_completion(db, user_id, completion_id)
    if str(data.event_id) != row.event_id or str(data.route_id) != row.feedback["routeId"]:
        raise HTTPException(409, "Идентификаторы события и маршрута нельзя изменять.")
    # Keep the original planned snapshot when correcting feedback after route reprocessing.
    if (
        data.actual_metrics.model_dump(mode="json", by_alias=True) != row.feedback["actualMetrics"]
        or data.model_dump(mode="json", by_alias=True)["actualTrackId"]
        != row.feedback["actualTrackId"]
    ):
        _, _, row.actual_metrics = snapshots(db, data)
    row.feedback = data.model_dump(mode="json", by_alias=True)
    row.updated_at = now()
    bump(profile)
    commit(db)
    return completion_view(row)


def delete_completion(db: Session, user_id: str, completion_id: str):
    profile = require_profile(db, user_id)
    row = require_completion(db, user_id, completion_id)
    row.deleted = True
    row.updated_at = now()
    bump(profile)
    commit(db)


def completion_view(row, today=None):
    today = today or date.today()
    return {
        "completionId": row.id,
        "routeName": row.route_name,
        **row.feedback,
        "plannedMetrics": row.planned_metrics,
        "actualMetrics": row.actual_metrics,
        "reportedMetrics": row.feedback["actualMetrics"],
        "loadClassification": classification(row.feedback),
        "recency": recency(date.fromisoformat(row.feedback["completedAt"]), today),
        "dataSource": "USER_FEEDBACK",
        "deleted": row.deleted,
        "createdAt": row.created_at.isoformat() + "Z",
        "updatedAt": row.updated_at.isoformat() + "Z",
    }


def history(db: Session, user_id: str, today=None):
    require_profile(db, user_id)
    rows = db.scalars(
        select(RouteCompletion)
        .where(RouteCompletion.user_id == user_id, RouteCompletion.deleted.is_(False))
        .order_by(RouteCompletion.created_at.desc(), RouteCompletion.id)
    ).all()
    return [completion_view(row, today) for row in rows]


def profile_view(db: Session, profile: CapabilityProfile, today=None):
    today = today or date.today()
    q = Questionnaire.model_validate(profile.questionnaire)
    completions = history(db, profile.user_id, today)
    groups = {"comfortableObservations": [], "highLoadObservations": [], "negativeObservations": []}
    group_names = {
        "COMFORTABLE": "comfortableObservations",
        "MODERATE": "comfortableObservations",
        "HIGH_LOAD": "highLoadObservations",
        "PHYSICAL_DIFFICULTY": "negativeObservations",
    }
    qualifying = 0
    for item in completions:
        # Never substitute planned full-route metrics for an unrecorded/partial actual hike.
        observation = {
            **item["actualMetrics"],
            **{
                key: item[key]
                for key in (
                    "completionId",
                    "routeId",
                    "completedAt",
                    "completionStatus",
                    "perceivedExertion",
                    "loadClassification",
                    "recency",
                    "dataSource",
                )
            },
            "plannedMetrics": item["plannedMetrics"],
        }
        group = group_names.get(item["loadClassification"])
        if group:
            groups[group].append(observation)
        if (
            item["recency"] in ("RECENT", "CURRENT")
            and item["completionStatus"] == "COMPLETED"
            and item["loadClassification"] != "INCONCLUSIVE"
            and all(
                item["actualMetrics"].get(k) is not None
                for k in ("distanceKm", "elevationGainM", "durationH")
            )
        ):
            qualifying += 1
    completeness = "LOW" if not completions else "MEDIUM"
    if qualifying >= max(1, settings.high_completeness_min_observations):
        completeness = "HIGH"
    status = (
        "INITIAL"
        if profile.version == 1
        else ("OBSERVED" if profile.version == 2 and len(completions) == 1 else "UPDATED")
    )
    return {
        "userId": profile.user_id,
        "profileVersion": profile.version,
        "profileStatus": status,
        "dataCompleteness": completeness,
        "questionnaire": profile.questionnaire,
        "physicalCapability": {
            "comfortableDistanceKm": range_value(DISTANCES, q.comfortable_distance),
            "comfortableDurationH": range_value(DURATIONS, q.comfortable_duration),
            "comfortableElevationM": q.comfortable_elevation_m.model_dump()
            if q.comfortable_elevation_m
            else None,
            "activityFrequency": q.activity_frequency,
            "perceivedExertion": q.perceived_exertion,
        },
        "hikingExperience": {
            "hikesLastYear": None if q.hikes_last_year == "UNKNOWN" else q.hikes_last_year,
            "maxDistanceKm": q.max_distance_km.model_dump() if q.max_distance_km else None,
            "maxDurationH": q.max_duration_h.model_dump() if q.max_duration_h else None,
            "maxElevationM": range_value(ELEVATIONS, q.max_elevation),
            "maxConsecutiveDays": DAYS[q.consecutive_days][0]
            if q.consecutive_days in ("NONE", "2")
            else None,
            "consecutiveDaysRange": range_value(DAYS, q.consecutive_days),
            "backpackExperienceKg": range_value(BACKPACKS, q.backpack_experience),
            "terrainExperience": q.terrain_experience,
            "source": "QUESTIONNAIRE",
            "observedTerrainExperience": sorted(
                {
                    t
                    for c in completions
                    if c["completionStatus"] == "COMPLETED"
                    for t in c["actualMetrics"]["terrainTypes"]
                }
            ),
            "observedExperienceSource": "USER_FEEDBACK",
        },
        "technicalSkills": {
            key: {"declared": value, "declaredSource": "QUESTIONNAIRE", "confirmed": "UNKNOWN"}
            for key, value in q.technical_skills.model_dump(by_alias=True).items()
        },
        "observedCapability": groups,
        "completionHistory": completions,
        "profileMetadata": {
            "createdAt": profile.created_at.isoformat() + "Z",
            "updatedAt": profile.updated_at.isoformat() + "Z",
            "evaluatedAt": today.isoformat(),
            "algorithmVersion": "capability-mvp-1.0",
            "fieldSources": {
                f"physicalCapability.{key}": "QUESTIONNAIRE"
                for key in (
                    "comfortableDistanceKm",
                    "comfortableDurationH",
                    "comfortableElevationM",
                    "activityFrequency",
                    "perceivedExertion",
                )
            },
            "completenessRule": {
                "pilotRule": True,
                "qualifyingObservations": qualifying,
                "highThreshold": settings.high_completeness_min_observations,
            },
            "warnings": ["ACTUAL_PATH_NOT_VERIFIED", "COMPLETENESS_RULE_REQUIRES_PILOT_VALIDATION"],
        },
    }
