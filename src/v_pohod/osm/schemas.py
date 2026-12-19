from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import Field

from v_pohod.processing.schemas import Schema


class OSMObject(Schema):
    osm_id: int
    osm_type: Literal["node", "way", "relation"]
    geometry: dict
    tags: dict[str, str]
    node_ids: list[int] = Field(default_factory=list)
    source: str = "OpenStreetMap"
    retrieved_at: datetime
    data_version: Optional[str] = None
    normalized: dict = Field(default_factory=dict)


class RouteSegment(Schema):
    segment_id: str
    route_id: str
    sequence: int
    start_distance_m: float
    end_distance_m: float
    distance_m: float
    osm_way_id: Optional[int] = None
    direction: Optional[Literal["FORWARD", "BACKWARD"]] = None
    match_status: Literal["MATCHED", "AMBIGUOUS", "UNMATCHED"]
    match_deviation_m: Optional[float] = None
    geometry: dict
    surface: str = "UNKNOWN"
    raw_surface: Optional[str] = None
    osm_tags: dict[str, str] = Field(default_factory=dict)
    path_type: Optional[str] = None
    track_type: Optional[str] = None
    smoothness: Optional[str] = None
    sac_scale: Optional[str] = None
    trail_visibility: Optional[str] = None
    trail_marking: Optional[str] = None
    foot_access: Optional[str] = None
    access_restrictions: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)


class RouteObstacle(Schema):
    id: str
    route_id: str
    type: str
    geometry: dict
    source: str = "OpenStreetMap"
    source_osm_id: int
    source_osm_type: str
    detection_method: str
    verification_status: Literal["UNVERIFIED", "REVIEW_REQUIRED", "VERIFIED", "REJECTED"]
    detected_at: datetime
    last_verified_at: Optional[datetime] = None
    properties: dict = Field(default_factory=dict)


class ObstacleOccurrence(Schema):
    obstacle_id: str
    route_id: str
    sequence: int
    distance_from_start_m: float
    segment_id: str


class OSMError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)
