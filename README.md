# v_pohod

Backend MVP for a service that helps tourists choose safer mountain routes using route parameters, user profile data, explainable scoring, and risk factors.

## Stack

- Python 3.9+
- FastAPI
- Pydantic v2
- SQLAlchemy 2.x
- Alembic
- SQLite for local development, PostgreSQL as the target production database

## Local Development

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
uvicorn v_pohod.main:app --reload
```

Health check:

```bash
curl http://127.0.0.1:8000/health
```

## Routes MVP

The first vertical slice stores route data, imports JSON datasets, exposes API endpoints, and renders a minimal server-side UI.
Route details render an interactive Leaflet/OpenStreetMap track when imported route data includes `route_points`.

UI:

- `GET /` - route catalog
- `GET /routes/upload` - JSON uploader
- `GET /routes/{id}` - route details

API:

- `GET /api/routes` - list routes
- `GET /api/routes/{id}` - get one route
- `POST /api/routes` - create one route
- `POST /api/routes/import` - upload a JSON file with one route, an array of routes, or `{ "routes": [...] }`

Sample import file:

```bash
curl -H "Content-Type: application/json" --data-binary @data/sample_routes.json http://127.0.0.1:8000/api/routes/import
```

Route points format:

```json
{
  "route_points": [
    { "lat": 43.5651, "lon": 41.2806, "title": "Старт" },
    { "lat": 43.5891, "lon": 41.3102, "title": "Озера" }
  ]
}
```

## KML Route Processing

Open `http://127.0.0.1:8000/tracks` to upload KML or KMZ and view its map, elevation
profile, metrics and processing status. The JSON catalog remains a separate
workflow; processing a track does not publish a tour or invent difficulty,
duration or guide information.

```bash
curl -F 'file=@tests/fixtures/kuzemkino.kml' \
  http://127.0.0.1:8000/api/v1/routes/import
```

The response is HTTP 202 with `routeId` (UUID) and `processingStatus`.
Processing runs in the application process, with persisted jobs and intermediate
results in the `processed_routes` table. Poll the status before reading results:

- `GET /api/v1/routes/{uuid}/processing`
- `GET /api/v1/routes/{uuid}/profile`
- `GET /api/v1/routes/{uuid}/geometry` (original ordered coordinates and altitude mode)
- `GET /api/v1/routes/{uuid}/elevation-profile` (raw and smoothed DEM heights, segments)
- `GET /api/v1/routes/{uuid}/source` (byte-for-byte original KML)
- `POST /api/v1/routes/{uuid}/reprocess`

Import accepts optional multipart fields `name`, `source`, `sourceUrl`.
KMZ uses root `doc.kml`, or a single KML entry if no root document exists.
Original archive bytes are retained and `/source` downloads the original KMZ.
Extraction stays in memory; images and external references are not loaded.
Limits: 256 entries, 20 MiB expanded archive, configured file limit for extracted
KML. Unsafe paths, symlinks, encryption, duplicate names and ambiguous KML are rejected.
Malformed XML, forbidden DTD/entities, unsupported geometry and invalid
coordinates are rejected with HTTP 400 and a public error code. Oversized
uploads receive HTTP 413, including streamed multipart bodies.

See [Route Processing](docs/route-processing.md) for settings, numerical
assumptions, lifecycle, limits and the actual test-track results.

Missing SRTM elevations automatically fall back to OpenTopoData `mapzen`.
Configure `RP_DEM_FALLBACK_DATASET` (empty to disable). Actual per-point datasets
and fallback counts are retained in the elevation profile; known SRTM values
are not overwritten. Reprocess existing routes to apply the new setting.

## OSM Enrichment

KML import also starts independent Overpass/Valhalla enrichment. The track page
shows matching coverage, surface/SAC/visibility distributions, obstacles and
repeated occurrences. Original geometry and DEM metrics are never replaced.

Use Python 3.12+ with modern OpenSSL for the default public Valhalla endpoint.
On this machine a verified environment is available as `.venv-modern`:

```bash
source .venv-modern/bin/activate
uvicorn v_pohod.main:app --host 127.0.0.1 --port 8000
```

- `POST /api/v1/routes/{uuid}/osm-enrichment` - start or rerun, HTTP 202
- `GET /api/v1/routes/{uuid}/osm-enrichment` - status, result and version history
- `GET /api/v1/routes/{uuid}/segments` - original-distance traversal segments
- `GET /api/v1/routes/{uuid}/obstacles` - unique objects and repeated occurrences
- `GET /api/v1/routes/{uuid}/osm-objects` - geometries, raw tags and provenance

`GET /api/v1/routes/{uuid}/profile` includes `osmEnrichment`. Failed reruns
retain the previous published result. See [OSM Enrichment](docs/osm-enrichment.md)
for configuration, limitations and the real KML verification report.

## Capability Profiling

Open `http://127.0.0.1:8000/profile` for the eight-question hiking profile,
completion feedback and editable history. Capability Profiling keeps declared
abilities separate from observed load; it does not yet recommend routes.
The UI uses local user `local`; authentication is not implemented. Keep this
MVP on localhost. API and provisional completeness rules are documented in
[Capability Profiling](docs/capability-profiling.md).

## Matching Engine

Open `http://127.0.0.1:8000/matching` to assess processed UUID tracks against the
local profile, hard constraints and preferences. Supply reviewed route facts at
`/tracks/{uuid}/requirements`; unknown access/obstacles are not assumed safe.
POST `/api/v1/users/{id}/matches` supports batches of up to 100 routes.
Rules, evidence policies and limitations: [Matching Engine](docs/matching-engine.md).

## Verification

```bash
source .venv/bin/activate
python -m pytest -q
ruff check --isolated --select E,F,I --ignore E501 src/v_pohod/processing tests
RUN_LIVE_DEM=1 python -m pytest -q -m live_dem
RUN_LIVE_OSM=1 python -m pytest -q -m live_osm
```

Normal tests use a fixed provider and make no external calls. The optional
live test queries the public Open Topo Data API and needs network access.
