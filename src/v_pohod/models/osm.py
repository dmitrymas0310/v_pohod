from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from v_pohod.db.base import Base


class EnrichmentState(Base):
    __tablename__ = "route_enrichment_state"
    route_id: Mapped[str] = mapped_column(ForeignKey("processed_routes.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    current_run_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    published_run_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="NOT_STARTED")
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class EnrichmentRun(Base):
    __tablename__ = "route_enrichment_runs"
    __table_args__ = (UniqueConstraint("route_id", "version"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    route_id: Mapped[str] = mapped_column(ForeignKey("processed_routes.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    token: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(30))
    step: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    config: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    osm_objects: Mapped[list] = mapped_column(JSON, default=list)
    matching_response: Mapped[dict] = mapped_column(JSON, default=dict)
    segments: Mapped[list] = mapped_column(JSON, default=list)
    obstacles: Mapped[list] = mapped_column(JSON, default=list)
    occurrences: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    errors: Mapped[list] = mapped_column(JSON, default=list)


class OSMQueryCache(Base):
    __tablename__ = "osm_query_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    retrieved_at: Mapped[datetime] = mapped_column(DateTime)
    payload: Mapped[dict] = mapped_column(JSON)
