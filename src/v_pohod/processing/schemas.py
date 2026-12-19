from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

Status = Literal[
    "PENDING",
    "PARSING",
    "GEOMETRY_PROCESSED",
    "ELEVATION_ENRICHING",
    "ELEVATION_PROCESSED",
    "METRICS_CALCULATING",
    "READY",
    "PARTIALLY_PROCESSED",
    "FAILED",
]
TERMINAL_STATUSES = ("READY", "PARTIALLY_PROCESSED", "FAILED")


class Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Warning(Schema):
    code: str
    message: str


class Point(Schema):
    lon: float
    lat: float
    altitude: Optional[float] = None


class Source(Schema):
    format: str = "KML"
    archive_entry: Optional[str] = None
    name: Optional[str] = None
    source_url: Optional[str] = None
    uploaded_at: datetime


class Geometry(Schema):
    type: str = "LineString"
    is_closed: bool
    has_repeated_sections: bool
    start_point: list[float]
    end_point: list[float]
    altitude_mode: str
    original_point_count: int
    calculation_point_count: int
    adjacent_duplicate_count: int


class Metrics(Schema):
    distance2d_m: Optional[float] = Field(default=None, alias="distance2dM")
    distance3d_m: Optional[float] = Field(default=None, alias="distance3dM")
    elevation_gain_m: Optional[float] = None
    elevation_loss_m: Optional[float] = None
    max_ascent_slope_pct: Optional[float] = None
    max_descent_slope_pct: Optional[float] = None
    average_ascent_slope_pct: Optional[float] = None
    average_descent_slope_pct: Optional[float] = None
    estimated_moving_time_min: Optional[float] = None
    estimated_total_time_min: Optional[float] = None


class ElevationMetadata(Schema):
    source: str
    dataset: str
    dataset_version: Optional[str] = None
    sampling_step_m: float
    smoothing_method: str = "median"
    smoothing_window: int
    slope_baseline_m: float
    sample_count: int = 0
    missing_count: int = 0
    datasets_used: list[str] = Field(default_factory=list)
    fallback_sample_count: int = 0


class Processing(Schema):
    status: Status = "PENDING"
    current_step: str = "QUEUED"
    algorithm_version: str
    processed_at: Optional[datetime] = None
    warnings: list[Warning] = Field(default_factory=list)
    error_code: Optional[str] = None
    parameters: dict = Field(default_factory=dict)


class RouteProfile(Schema):
    route_id: str
    name: str
    source: Source
    geometry: Geometry
    metrics: Metrics = Field(default_factory=Metrics)
    elevation: ElevationMetadata
    processing: Processing
    osm_enrichment: Optional[dict] = None


class ElevationSample(Schema):
    lon: float
    lat: float
    distance_m: float
    raw_elevation_m: Optional[float] = None
    elevation_m: Optional[float] = None
    elevation_dataset: Optional[str] = None


class Segment(Schema):
    start_distance_m: float
    end_distance_m: float
    distance2d_m: float = Field(alias="distance2dM")
    delta_elevation_m: float
    slope: float
    slope_pct: float
    speed_kmh: float
    moving_time_min: float


class ImportResult(Schema):
    route_id: str
    processing_status: Status
