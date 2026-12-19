from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RouteBase(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    region: str = Field(min_length=2, max_length=120)
    description: str = ""
    duration_days: int = Field(ge=1, le=60)
    distance_km: float = Field(gt=0, le=1000)
    elevation_gain_m: int = Field(ge=0, le=100000)
    difficulty_score: int = Field(ge=1, le=10)
    difficulty_label: str = Field(min_length=2, max_length=40)
    season: str = ""
    has_guide: bool = True
    day_plan: list[dict[str, object]] = Field(default_factory=list)
    route_points: list[dict[str, object]] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    source: str = ""


class RouteCreate(RouteBase):
    pass


class RouteRead(RouteBase):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RouteImportResult(BaseModel):
    imported_count: int
    routes: list[RouteRead]
