from __future__ import annotations

from datetime import date
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel


class Schema(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="forbid", allow_inf_nan=False
    )


class Range(Schema):
    min: float = Field(ge=0)
    max: Optional[float] = Field(default=None, ge=0)
    source: Literal["QUESTIONNAIRE"] = "QUESTIONNAIRE"

    @model_validator(mode="after")
    def ordered(self):
        if self.max is not None and self.min > self.max:
            raise ValueError("Range minimum must not exceed maximum")
        return self


Experience = Literal["YES", "NO", "UNKNOWN"]


class TechnicalSkills(Schema):
    marked_trails_experience: Experience = "UNKNOWN"
    unmarked_trails_experience: Experience = "UNKNOWN"
    rocky_terrain_experience: Experience = "UNKNOWN"
    steep_descent_experience: Experience = "UNKNOWN"
    ford_crossing_experience: Experience = "UNKNOWN"


class Questionnaire(Schema):
    comfortable_distance: Literal["UP_TO_5", "5_10", "10_15", "15_20", "OVER_20"]
    comfortable_duration: Literal["UP_TO_2", "2_4", "4_6", "6_8", "OVER_8"]
    activity_frequency: Literal["LESS_THAN_WEEKLY", "1_PER_WEEK", "2_3_PER_WEEK", "4_PLUS_PER_WEEK"]
    perceived_exertion: Literal["EASY", "MODERATE", "HARD", "VERY_HARD"]
    hikes_last_year: Literal["UNKNOWN", "0", "1_2", "3_5", "6_10", "OVER_10"]
    max_elevation: Literal["UNKNOWN", "UP_TO_300", "300_600", "600_1000", "OVER_1000"]
    consecutive_days: Literal["UNKNOWN", "NONE", "2", "3_4", "5_PLUS"]
    backpack_experience: Literal["UNKNOWN", "UP_TO_5", "5_10", "10_15", "OVER_15"]
    comfortable_elevation_m: Optional[Range] = None
    max_distance_km: Optional[Range] = None
    max_duration_h: Optional[Range] = None
    terrain_experience: list[
        Literal[
            "MARKED_TRAIL", "UNMARKED_TRAIL", "ROCKY", "STEEP_DESCENT", "FORD", "FOREST", "MOUNTAIN"
        ]
    ] = Field(default_factory=list, max_length=7)
    technical_skills: TechnicalSkills = Field(default_factory=TechnicalSkills)


class ActualMetrics(Schema):
    distance_km: Optional[float] = Field(default=None, ge=0)
    elevation_gain_m: Optional[float] = Field(default=None, ge=0)
    duration_h: Optional[float] = Field(default=None, gt=0)
    terrain_types: list[
        Literal[
            "MARKED_TRAIL", "UNMARKED_TRAIL", "ROCKY", "STEEP_DESCENT", "FORD", "FOREST", "MOUNTAIN"
        ]
    ] = Field(default_factory=list, max_length=7)


class CompletionInput(Schema):
    event_id: UUID
    route_id: UUID
    completed_at: date
    completion_status: Literal["COMPLETED", "PARTIAL", "NOT_COMPLETED"]
    perceived_exertion: int = Field(ge=1, le=5, strict=True)
    hardest_factors: list[
        Literal["DISTANCE", "ELEVATION", "DURATION", "TERRAIN", "BACKPACK", "WEATHER", "OTHER"]
    ] = Field(default_factory=list, max_length=7)
    talk_test: Optional[Literal["EASY_CONVERSATION", "SHORT_PHRASES", "FEW_WORDS", "UNKNOWN"]] = (
        None
    )
    completion_reason: Optional[
        Literal[
            "PHYSICAL_FATIGUE", "WEATHER", "TIME", "NAVIGATION", "EQUIPMENT", "OTHER", "UNKNOWN"
        ]
    ] = None
    next_load_preference: Literal["LESS", "SAME", "MORE", "UNKNOWN"]
    actual_metrics: ActualMetrics = Field(default_factory=ActualMetrics)
    actual_track_id: Optional[UUID] = None

    @model_validator(mode="after")
    def consistent(self):
        if self.completed_at > date.today():
            raise ValueError("Completion date cannot be in the future")
        if self.completion_status == "COMPLETED" and self.completion_reason is not None:
            raise ValueError("Completed routes cannot have a non-completion reason")
        if self.completion_status != "COMPLETED" and self.completion_reason is None:
            raise ValueError("Incomplete routes require a reason, including UNKNOWN")
        return self


class PhysicalCapability(Schema):
    comfortable_distance_km: Range
    comfortable_duration_h: Range
    comfortable_elevation_m: Optional[Range]
    activity_frequency: str
    perceived_exertion: str


class HikingExperience(Schema):
    hikes_last_year: Optional[str]
    max_distance_km: Optional[Range]
    max_duration_h: Optional[Range]
    max_elevation_m: Optional[Range]
    max_consecutive_days: Optional[int]
    consecutive_days_range: Optional[Range]
    backpack_experience_kg: Optional[Range]
    terrain_experience: list[str]
    source: Literal["QUESTIONNAIRE"]
    observed_terrain_experience: list[str]
    observed_experience_source: Literal["USER_FEEDBACK"]


class SkillEvidence(Schema):
    declared: Experience
    declared_source: Literal["QUESTIONNAIRE"]
    confirmed: Experience


class ObservedCapability(Schema):
    comfortable_observations: list[dict]
    high_load_observations: list[dict]
    negative_observations: list[dict]


class UserCapabilityProfile(Schema):
    user_id: str
    profile_version: int
    profile_status: Literal["INITIAL", "OBSERVED", "UPDATED"]
    data_completeness: Literal["LOW", "MEDIUM", "HIGH"]
    questionnaire: Questionnaire
    physical_capability: PhysicalCapability
    hiking_experience: HikingExperience
    technical_skills: dict[str, SkillEvidence]
    observed_capability: ObservedCapability
    completion_history: list[dict]
    profile_metadata: dict
