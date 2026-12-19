from __future__ import annotations

import asyncio
from typing import Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from fastapi.responses import Response
from sqlalchemy.orm import Session

from v_pohod.db.session import SessionLocal, get_db
from v_pohod.processing.config import processing_settings
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.schemas import ImportResult, RouteProfile
from v_pohod.processing.service import process_route
from v_pohod.repositories.processed_routes import (
    create_processed_route,
    enqueue_reprocessing,
    get_processed_route,
)

router = APIRouter(prefix="/api/v1/routes", tags=["route-processing"])


def schedule_processing(background: BackgroundTasks, route_id: str, token: str):
    from v_pohod.osm.config import osm_settings
    from v_pohod.osm.service import enrich_route
    from v_pohod.repositories.osm import enqueue_enrichment

    with SessionLocal() as db:
        run, created = enqueue_enrichment(db, route_id, osm_settings)
        run_id, osm_token = run.id, run.token

    async def process_independently():
        jobs = [asyncio.to_thread(process_route, route_id, token, SessionLocal)]
        if created:
            jobs.append(asyncio.to_thread(enrich_route, run_id, osm_token, SessionLocal))
        await asyncio.gather(*jobs)

    background.add_task(process_independently)


def require_route(route_id: UUID, db: Session):
    route = get_processed_route(db, str(route_id))
    if route is None:
        raise HTTPException(404, "Маршрут не найден.")
    return route


@router.post("/import", status_code=202, response_model=ImportResult)
async def import_kml(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None, max_length=160),
    source: Optional[str] = Form(default=None, max_length=240),
    sourceUrl: Optional[str] = Form(default=None, max_length=2000),
    db: Session = Depends(get_db),
):
    try:
        content = await file.read(processing_settings.max_file_bytes + 1)
    finally:
        await file.close()
    if len(content) > processing_settings.max_file_bytes:
        raise HTTPException(
            413, {"code": "FILE_TOO_LARGE", "message": "Превышен размер файла трека."}
        )
    try:
        route = create_processed_route(
            db,
            content,
            (name or "").strip(),
            (source or "").strip(),
            sourceUrl or "",
            processing_settings,
            filename=file.filename,
        )
    except ProcessingError as exc:
        raise HTTPException(400, {"code": exc.code, "message": exc.message}) from exc
    schedule_processing(background, route.id, route.run_token)
    return ImportResult(route_id=route.id, processing_status="PENDING")


@router.get("/{route_id}/processing")
def processing_status(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    processing = route.profile["processing"]
    return {
        "routeId": route.id,
        "status": route.status,
        "currentStep": route.current_step,
        "warnings": processing["warnings"],
        "errorCode": processing.get("errorCode"),
    }


@router.get("/{route_id}/profile", response_model=RouteProfile)
def route_profile(route_id: UUID, db: Session = Depends(get_db)):
    from v_pohod.repositories.osm import enrichment_view

    route = require_route(route_id, db)
    view, _ = enrichment_view(db, route.id)
    return {**route.profile, "osmEnrichment": view}


@router.get("/{route_id}/geometry")
def route_geometry(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    return {
        "type": "LineString",
        "altitudeMode": route.altitude_mode,
        "coordinates": [
            [p["lon"], p["lat"]] + ([p["altitude"]] if p["altitude"] is not None else [])
            for p in route.original_geometry
        ],
    }


@router.get("/{route_id}/elevation-profile")
def elevation_profile(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    return {"routeId": route.id, "points": route.elevation_profile, "segments": route.segments}


@router.get("/{route_id}/source")
def original_kml(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    source_format = route.profile["source"]["format"]
    media_types = {
        "KMZ": "application/vnd.google-earth.kmz",
        "KML": "application/vnd.google-earth.kml+xml",
        "GPX": "application/gpx+xml",
    }
    return Response(
        content=route.original_file,
        media_type=media_types[source_format],
        headers={
            "Content-Disposition": f'attachment; filename="{route.id}.{source_format.lower()}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{route_id}/reprocess", status_code=202, response_model=ImportResult)
def reprocess(route_id: UUID, background: BackgroundTasks, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    previous_token = route.run_token
    token = enqueue_reprocessing(db, route, processing_settings)
    if token != previous_token:
        schedule_processing(background, route.id, token)
    db.refresh(route)
    return ImportResult(route_id=route.id, processing_status=route.status)
