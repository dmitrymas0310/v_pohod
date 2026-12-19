import json
import os
from pathlib import Path

import pytest

from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.osm.config import OSMSettings
from v_pohod.osm.service import enrich_route
from v_pohod.repositories.osm import enqueue_enrichment, enrichment_view
from v_pohod.repositories.processed_routes import create_processed_route


@pytest.mark.live_osm
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_OSM") != "1", reason="Set RUN_LIVE_OSM=1 for external requests"
)
def test_kuzemkino_live_osm(sessions, config):
    content = Path(__file__).with_name("fixtures").joinpath("kuzemkino.kml").read_bytes()
    with sessions() as db:
        route = create_processed_route(db, content, "", "", "", config)
        route_id, original = route.id, route.original_geometry
        run, _ = enqueue_enrichment(db, route_id, OSMSettings())
        run_id, token = run.id, run.token
    enrich_route(run_id, token, sessions)
    with sessions() as db:
        route = db.get(ProcessedRoute, route_id)
        view, run = enrichment_view(db, route_id)
        print(json.dumps(view, default=str, ensure_ascii=False))
        assert route.original_file == content
        assert route.original_geometry == original
        assert view["status"] in ("COMPLETED", "PARTIAL"), view["errors"]
        assert run.osm_objects
        assert sum(s["distanceM"] for s in run.segments) == pytest.approx(12743.092684, abs=0.001)
        assert sum(
            r["distanceM"] for r in view["result"]["surfaces"]["distribution"]
        ) == pytest.approx(12743.092684, abs=0.001)
