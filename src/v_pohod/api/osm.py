from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from v_pohod.api.processing import require_route
from v_pohod.db.session import SessionLocal, get_db
from v_pohod.osm.config import osm_settings
from v_pohod.osm.service import enrich_route
from v_pohod.repositories.osm import enqueue_enrichment, enrichment_view

router = APIRouter(prefix="/api/v1/routes", tags=["osm-enrichment"])


def schedule_enrichment(background, run):
    background.add_task(enrich_route, run.id, run.token, SessionLocal)


@router.post("/{route_id}/osm-enrichment", status_code=202)
def start_enrichment(route_id: UUID, background: BackgroundTasks, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    run, created = enqueue_enrichment(db, route.id, osm_settings)
    if created:
        schedule_enrichment(background, run)
    return {
        "routeId": route.id,
        "status": run.status,
        "enrichmentRunId": run.id,
        "enrichmentVersion": run.version,
    }


@router.get("/{route_id}/osm-enrichment")
def get_enrichment(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    view, data = enrichment_view(db, route.id)
    return {
        **view,
        "obstacles": data.obstacles if data else [],
        "occurrences": data.occurrences if data else [],
    }


@router.get("/{route_id}/segments")
def get_segments(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    view, data = enrichment_view(db, route.id)
    return {
        "routeId": route.id,
        "status": view["status"],
        "isPreviousResult": view.get("isPreviousResult", False),
        "enrichmentVersion": data.version if data else None,
        "segments": data.segments if data else [],
    }


@router.get("/{route_id}/obstacles")
def get_obstacles(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    view, data = enrichment_view(db, route.id)
    return {
        "routeId": route.id,
        "status": view["status"],
        "isPreviousResult": view.get("isPreviousResult", False),
        "enrichmentVersion": data.version if data else None,
        "obstacles": data.obstacles if data else [],
        "occurrences": data.occurrences if data else [],
    }


@router.get("/{route_id}/osm-objects")
def get_osm_objects(route_id: UUID, db: Session = Depends(get_db)):
    route = require_route(route_id, db)
    _, data = enrichment_view(db, route.id)
    return {"routeId": route.id, "objects": data.osm_objects if data else []}
