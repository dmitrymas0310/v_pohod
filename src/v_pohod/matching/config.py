from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import Field, model_validator

from v_pohod.capability.schemas import Schema


class Thresholds(Schema):
    match: float = Field(gt=0)
    slightly_above: float = Field(gt=0)
    above: float = Field(gt=0)

    @model_validator(mode="after")
    def increasing(self):
        if not self.match < self.slightly_above < self.above:
            raise ValueError("Thresholds must be strictly increasing")
        return self


class HistoryAges(Schema):
    recent_months: int = Field(gt=0)
    current_months: int = Field(gt=0)
    historical_months: int = Field(gt=0)

    @model_validator(mode="after")
    def increasing(self):
        if not self.recent_months < self.current_months < self.historical_months:
            raise ValueError("History ages must be strictly increasing")
        return self


class Rules(Schema):
    matching_version: str
    osm_obstacles_enabled: bool = False
    thresholds: dict[str, Thresholds]
    similarity_threshold: float = Field(ge=0, le=1)
    similar_routes_limit: int = Field(ge=1, le=20)
    epsilon: dict[str, float]
    history_age_thresholds: HistoryAges
    high_confidence_min_confirmed: int = Field(ge=2)
    route_review_max_age_days: int = Field(ge=1)

    @model_validator(mode="after")
    def dimensions(self):
        if set(self.thresholds) != {"distance", "elevation", "duration"}:
            raise ValueError("Three matching dimensions required")
        if set(self.epsilon) != set(self.thresholds) or any(v <= 0 for v in self.epsilon.values()):
            raise ValueError("Positive epsilon for each dimension required")
        return self

    def fingerprint(self):
        encoded = json.dumps(
            self.model_dump(mode="json", by_alias=True), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(encoded.encode()).hexdigest()


rules = Rules.model_validate_json(Path(__file__).with_name("rules.json").read_text())
