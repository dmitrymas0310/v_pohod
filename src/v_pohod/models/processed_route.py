from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from v_pohod.db.base import Base


class ProcessedRoute(Base):
    __tablename__ = "processed_routes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    original_file: Mapped[bytes] = mapped_column(LargeBinary)
    original_geometry: Mapped[list] = mapped_column(JSON)
    altitude_mode: Mapped[str] = mapped_column(String(40))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(40), index=True)
    current_step: Mapped[str] = mapped_column(String(40))
    run_token: Mapped[str] = mapped_column(String(36))
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    profile: Mapped[dict] = mapped_column(JSON)
    elevation_profile: Mapped[list] = mapped_column(JSON, default=list)
    segments: Mapped[list] = mapped_column(JSON, default=list)
