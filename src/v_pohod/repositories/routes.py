from __future__ import annotations

from typing import Optional

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from v_pohod.models.route import Route
from v_pohod.schemas.route import RouteCreate


def list_routes(db: Session, *, region: Optional[str] = None) -> list[Route]:
    stmt: Select[tuple[Route]] = select(Route).order_by(Route.created_at.desc(), Route.id.desc())
    if region:
        stmt = stmt.where(Route.region.ilike(f"%{region}%"))
    return list(db.scalars(stmt).all())


def get_route(db: Session, route_id: int) -> Optional[Route]:
    return db.get(Route, route_id)


def create_route(db: Session, route_in: RouteCreate) -> Route:
    route = Route(**route_in.model_dump())
    db.add(route)
    db.commit()
    db.refresh(route)
    return route


def create_routes(db: Session, routes_in: list[RouteCreate]) -> list[Route]:
    routes = [Route(**route_in.model_dump()) for route_in in routes_in]
    db.add_all(routes)
    db.commit()
    for route in routes:
        db.refresh(route)
    return routes
