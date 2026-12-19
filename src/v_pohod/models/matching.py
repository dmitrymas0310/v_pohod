from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from v_pohod.db.base import Base


class UserMatchingOptions(Base):
    __tablename__ = "user_matching_options"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("capability_profiles.user_id"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    __mapper_args__ = {"version_id_col": version}


class MatchingRouteRequirements(Base):
    __tablename__ = "matching_route_requirements"
    route_id: Mapped[str] = mapped_column(ForeignKey("processed_routes.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    __mapper_args__ = {"version_id_col": version}


class ObstacleReview(Base):
    __tablename__ = "matching_obstacle_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("processed_routes.id"), index=True)
    obstacle_id: Mapped[str] = mapped_column(String(200))
    osm_version: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime)
