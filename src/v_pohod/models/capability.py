from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from v_pohod.db.base import Base


class CapabilityProfile(Base):
    __tablename__ = "capability_profiles"

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    questionnaire: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)

    __mapper_args__ = {"version_id_col": version, "version_id_generator": False}


class RouteCompletion(Base):
    __tablename__ = "route_completions"
    __table_args__ = (UniqueConstraint("user_id", "event_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("capability_profiles.user_id"), index=True)
    event_id: Mapped[str] = mapped_column(String(36))
    original_request: Mapped[dict] = mapped_column(JSON)
    feedback: Mapped[dict] = mapped_column(JSON)
    planned_metrics: Mapped[dict] = mapped_column(JSON)
    actual_metrics: Mapped[dict] = mapped_column(JSON)
    route_name: Mapped[str] = mapped_column(String(160))
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
