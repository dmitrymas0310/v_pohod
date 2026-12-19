from __future__ import annotations

from datetime import date
from typing import Literal, Optional
from uuid import UUID

from pydantic import Field, model_validator

from v_pohod.capability.schemas import Schema

Terrain = Literal[
    "MARKED_TRAIL", "UNMARKED_TRAIL", "ROCKY", "STEEP_DESCENT", "FORD", "FOREST", "MOUNTAIN"
]
Obstacle = Literal["FORD", "ROCKY", "STEEP_DESCENT", "STEPS", "GATE", "FENCE", "WETLAND"]
Region = Literal["SAINT_PETERSBURG", "LENINGRAD_OBLAST", "OTHER", "UNKNOWN"]
RouteType = Literal["LOOP", "LINEAR", "OUT_AND_BACK", "UNKNOWN"]


class Constraints(Schema):
    max_distance_km: Optional[float] = Field(default=None, gt=0)
    max_duration_h: Optional[float] = Field(default=None, gt=0)
    max_elevation_gain_m: Optional[float] = Field(default=None, ge=0)
    excluded_obstacles: list[Obstacle] = Field(default_factory=list, max_length=7)
    excluded_terrain: list[Terrain] = Field(default_factory=list, max_length=7)
    allow_permit_required: bool = False


class Preferences(Schema):
    route_types: list[RouteType] = Field(default_factory=list, max_length=4)
    terrain_types: list[Terrain] = Field(default_factory=list, max_length=7)
    regions: list[Region] = Field(default_factory=list, max_length=4)


class MatchingOptions(Schema):
    constraints: Constraints = Field(default_factory=Constraints)
    preferences: Preferences = Field(default_factory=Preferences)
    navigation_experience: Literal["YES", "NO", "UNKNOWN"] = "UNKNOWN"


class RouteRequirements(Schema):
    activity: Literal["WALKING", "WATER", "CYCLING", "OTHER", "UNKNOWN"] = "UNKNOWN"
    region: Region = "UNKNOWN"
    duration_days: Optional[int] = Field(default=None, ge=1, strict=True)
    route_status: Literal["OPEN", "CLOSED", "SEASONAL", "UNKNOWN"] = "UNKNOWN"
    access: Literal["PUBLIC", "PERMIT_REQUIRED", "PROHIBITED", "UNKNOWN"] = "UNKNOWN"
    navigation_difficulty: Literal["MARKED", "UNMARKED", "DIFFICULT", "UNKNOWN"] = "UNKNOWN"
    route_type: RouteType = "UNKNOWN"
    terrain_types: Optional[list[Terrain]] = Field(default=None, max_length=7)
    technical_obstacles: Optional[list[Obstacle]] = Field(default=None, max_length=7)
    reviewed_at: Optional[date] = None
    source_note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def review_date(self):
        if self.reviewed_at is not None and self.reviewed_at > date.today():
            raise ValueError("Review date cannot be in the future")
        return self


class ObstacleReviewRequest(Schema):
    obstacle_id: str = Field(min_length=1, max_length=200)
    osm_version: int = Field(ge=1)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["CONFIRMED", "REJECTED", "UNRESOLVED"]
    reviewed_at: date
    source_note: str = Field(min_length=3, max_length=1000)

    @model_validator(mode="after")
    def review_valid(self):
        if self.reviewed_at > date.today():
            raise ValueError("Review date cannot be in the future")
        if len(self.source_note.strip()) < 3:
            raise ValueError("Document the review source")
        return self


class MatchRequest(Schema):
    route_ids: list[UUID] = Field(min_length=1, max_length=100)
    options: Optional[MatchingOptions] = None


DimensionStatus = Literal["MATCH", "SLIGHTLY_ABOVE", "ABOVE", "SIGNIFICANTLY_ABOVE", "UNKNOWN"]
MatchStatus = Literal[
    "MATCH",
    "ABOVE_USUAL_LOAD",
    "SIGNIFICANTLY_ABOVE",
    "INSUFFICIENT_DATA",
    "NEEDS_VERIFICATION",
    "EXCLUDED",
]


class DimensionMatch(Schema):
    status: DimensionStatus
    route_value: Optional[float]
    user_reference_value: Optional[dict]
    ratio: Optional[float] = None
    ratio_min: Optional[float] = None
    ratio_max: Optional[float] = None
    possible_categories: list[DimensionStatus] = Field(default_factory=list)
    uncertainty: bool = False
    unit: str
    source: str = "QUESTIONNAIRE"
    reference_provenance: dict = Field(default_factory=dict)


class MatchResult(Schema):
    route_id: str
    route_name: str
    eligibility_status: Literal["ELIGIBLE", "EXCLUDED", "NEEDS_VERIFICATION"]
    match_status: MatchStatus
    confidence: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    confidence_reasons: list[str] = Field(default_factory=list)
    rank: Optional[int] = None
    dimensions: dict[str, DimensionMatch] = Field(default_factory=dict)
    constraint_checks: list[dict] = Field(default_factory=list)
    skills_status: Literal[
        "CONFIRMED", "DECLARED", "NOT_CONFIRMED", "INSUFFICIENT", "NOT_REQUIRED"
    ] = "NOT_CONFIRMED"
    skill_checks: list[dict] = Field(default_factory=list)
    similar_routes: list[str] = Field(default_factory=list)
    historical_evidence: list[dict] = Field(default_factory=list)
    explanation_factors: list[dict] = Field(default_factory=list)
    ranking_factors: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    route_data_version: dict = Field(default_factory=dict)


class MatchResponse(Schema):
    user_id: str
    matching_version: str
    rules_hash: str
    profile_version: int
    options_version: int
    options_hash: str
    evaluated_at: date
    results: list[MatchResult]
    recommended_route_ids: list[str]
