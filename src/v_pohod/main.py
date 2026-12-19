from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from v_pohod.api.capability import router as capability_router
from v_pohod.api.health import router as health_router
from v_pohod.api.matching import router as matching_router
from v_pohod.api.osm import router as osm_router
from v_pohod.api.processing import router as processing_router
from v_pohod.api.routes import router as routes_router
from v_pohod.api.upload_limit import UploadLimitMiddleware
from v_pohod.core.config import settings
from v_pohod.db.base import Base
from v_pohod.db.session import SessionLocal, engine, ensure_sqlite_route_schema
from v_pohod.osm.service import enrich_route
from v_pohod.processing.service import process_route
from v_pohod.repositories.osm import recoverable_enrichments
from v_pohod.repositories.processed_routes import recoverable_jobs
from v_pohod.ui.capability import router as capability_ui_router
from v_pohod.ui.matching import router as matching_ui_router
from v_pohod.ui.processing import router as processing_ui_router
from v_pohod.ui.routes import router as ui_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=engine)
    ensure_sqlite_route_schema()
    stopping = asyncio.Event()
    tasks = set()

    async def recover_jobs():
        while not stopping.is_set():
            with SessionLocal() as db:
                jobs = recoverable_jobs(db)
                osm_jobs = recoverable_enrichments(db)
            for route_id, token in jobs:
                task = asyncio.create_task(
                    asyncio.to_thread(process_route, route_id, token, SessionLocal)
                )
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            for run_id, token in osm_jobs:
                task = asyncio.create_task(
                    asyncio.to_thread(enrich_route, run_id, token, SessionLocal)
                )
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            try:
                await asyncio.wait_for(stopping.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass

    recovery_task = asyncio.create_task(recover_jobs())
    try:
        yield
    finally:
        stopping.set()
        await recovery_task
        if tasks:
            await asyncio.gather(*tasks)


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.include_router(health_router)
    app.include_router(routes_router)
    app.include_router(processing_router)
    app.include_router(osm_router)
    app.include_router(capability_router)
    app.include_router(matching_router)
    app.add_middleware(UploadLimitMiddleware)
    app.include_router(ui_router)
    app.include_router(processing_ui_router)
    app.include_router(capability_ui_router)
    app.include_router(matching_ui_router)
    return app


app = create_app()
