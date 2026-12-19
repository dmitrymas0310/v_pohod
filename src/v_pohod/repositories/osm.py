from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError

from v_pohod.models.osm import EnrichmentRun, EnrichmentState
from v_pohod.repositories.processed_routes import utcnow

ACTIVE = ("PENDING", "RUNNING")


def enqueue_enrichment(db, route_id, config):
    state = db.get(EnrichmentState, route_id)
    if state is None:
        db.add(EnrichmentState(route_id=route_id, version=0, status="NOT_STARTED"))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        state = db.get(EnrichmentState, route_id)
    run_id = str(uuid4())
    previous_id, version = state.current_run_id, state.version
    result = db.execute(
        update(EnrichmentState)
        .where(
            EnrichmentState.route_id == route_id,
            EnrichmentState.version == version,
            or_(~EnrichmentState.status.in_(ACTIVE), EnrichmentState.lease_until < utcnow()),
        )
        .values(
            version=version + 1,
            current_run_id=run_id,
            status="PENDING",
            lease_until=utcnow() + timedelta(seconds=config.lease_seconds),
        )
    )
    if not result.rowcount:
        db.rollback()
        db.refresh(state)
        return db.get(EnrichmentRun, state.current_run_id), False
    if previous_id:
        previous = db.get(EnrichmentRun, previous_id)
        if previous and previous.status in ACTIVE:
            previous.status = "FAILED"
            previous.processed_at = utcnow()
            previous.errors = [
                {"code": "ENRICHMENT_LEASE_EXPIRED", "message": "Предыдущий запуск прерван."}
            ]
    run = EnrichmentRun(
        id=run_id,
        route_id=route_id,
        version=version + 1,
        token=str(uuid4()),
        status="PENDING",
        step="QUEUED",
        started_at=utcnow(),
        config=config.model_dump(),
        result={},
        osm_objects=[],
        matching_response={},
        segments=[],
        obstacles=[],
        occurrences=[],
        warnings=[],
        errors=[],
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run, True


def enrichment_view(db, route_id):
    state = db.get(EnrichmentState, route_id)
    if not state:
        return {"routeId": route_id, "status": "NOT_STARTED", "result": None}, None
    current = db.get(EnrichmentRun, state.current_run_id)
    published = db.get(EnrichmentRun, state.published_run_id) if state.published_run_id else None
    data = published or current
    view = {
        "routeId": route_id,
        "status": state.status,
        "currentStep": current.step,
        "enrichmentRunId": current.id,
        "enrichmentVersion": current.version,
        "publishedVersion": published.version if published else None,
        "isPreviousResult": bool(published and published.id != current.id),
        "warnings": current.warnings,
        "errors": current.errors,
        "result": data.result or None,
        "runs": [
            {
                "enrichmentRunId": run.id,
                "enrichmentVersion": run.version,
                "status": run.status,
                "startedAt": run.started_at,
                "processedAt": run.processed_at,
            }
            for run in db.scalars(
                select(EnrichmentRun)
                .where(EnrichmentRun.route_id == route_id)
                .order_by(EnrichmentRun.version.desc())
            ).all()
        ],
    }
    return view, data


def recoverable_enrichments(db):
    return list(
        db.execute(
            select(EnrichmentRun.id, EnrichmentRun.token)
            .join(
                EnrichmentState,
                EnrichmentState.current_run_id == EnrichmentRun.id,
            )
            .where(
                or_(
                    EnrichmentState.status == "PENDING",
                    (EnrichmentState.status == "RUNNING")
                    & (EnrichmentState.lease_until < utcnow()),
                )
            )
        ).all()
    )
