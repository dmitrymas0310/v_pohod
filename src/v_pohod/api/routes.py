from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from v_pohod.db.session import get_db
from v_pohod.repositories.routes import create_route, create_routes, get_route, list_routes
from v_pohod.schemas.route import RouteCreate, RouteImportResult, RouteRead
from v_pohod.services.route_importer import RouteImportError, parse_routes_json

router = APIRouter(prefix="/api/routes", tags=["routes"])


@router.get("", response_model=list[RouteRead])
def read_routes(region: Optional[str] = None, db: Session = Depends(get_db)) -> list[RouteRead]:
    return list_routes(db, region=region)


@router.get("/{route_id}", response_model=RouteRead)
def read_route(route_id: int, db: Session = Depends(get_db)) -> RouteRead:
    route = get_route(db, route_id)
    if route is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route not found")
    return route


@router.post("", response_model=RouteRead, status_code=status.HTTP_201_CREATED)
def add_route(route_in: RouteCreate, db: Session = Depends(get_db)) -> RouteRead:
    return create_route(db, route_in)


@router.post("/import", response_model=RouteImportResult, status_code=status.HTTP_201_CREATED)
async def import_routes(request: Request, db: Session = Depends(get_db)) -> RouteImportResult:
    try:
        parsed_routes = parse_routes_json(await request.body())
    except RouteImportError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    imported_routes = create_routes(db, parsed_routes)
    return RouteImportResult(imported_count=len(imported_routes), routes=imported_routes)
