# Route Processing MVP

## Missing Elevation Fallback

`RP_DEM_DATASET=srtm90m` remains the primary dataset.
`RP_DEM_FALLBACK_DATASET=mapzen` is now the default reserve; an empty value disables
fallback. After a valid primary response, only points with null elevation are
requested from the reserve, using the same batching, rate limit, quota, timeouts,
retries and response validation. Known primary values are never overwritten.
Primary HTTP failures still follow the existing unavailable-provider behavior.
Reserve failures preserve known heights and leave missing values null.

Route Profile exposes `elevation.datasetsUsed` and `fallbackSampleCount`.
Each elevation-profile point records `elevationDataset`; `elevation.dataset`
lists the actually used datasets. Warnings include `DEM_FALLBACK_USED`,
`DEM_FALLBACK_UNAVAILABLE` and `MIXED_DEM_DATASETS`. Dataset boundaries can affect
slope calculations; these data are not navigation- or survey-grade.
See [Mapzen coverage](https://www.opentopodata.org/datasets/mapzen/).

Missing elevations after both providers still produce PARTIALLY_PROCESSED, not
fabricated zero heights. Saved routes obtain current fallback settings when
reprocessed. The full offline suite now passes 88 tests (2 opt-in live tests skipped).

Live verification on 2026-10-11: both existing northern routes are READY with no
missing elevations. Ohta: 339 Mapzen samples, 3D 4010.66 m, gain/loss 18/17 m.
Abramovshchina: 155 Mapzen samples, 3D 2772.83 m, gain/loss 19/10 m, estimated
walking time 33.94 minutes (39.03 with rest). The Ohta file is labelled a water
route; its current Tobler estimate is a walking estimate, not paddling time.

## KMZ Import

The existing multipart import endpoint and `/tracks` accept KML and KMZ.
Root `doc.kml` takes precedence; otherwise exactly one KML must be present.
`source.format=KMZ` and `source.archiveEntry` record the document. `/source`
returns the byte-for-byte original KMZ with its MIME type and extension.
Reprocessing uses saved coordinates. XML/geometry validation is unchanged.

Archives are read in memory, never extracted to disk. Limits: 256 entries,
20 MiB declared expanded size, `RP_MAX_FILE_BYTES` for both upload and KML.
Unsafe paths, symlinks, encryption, duplicate names, unsupported compression and
ambiguous/corrupt ZIPs are rejected. Images and external links are not loaded.
Multiple LineStrings remain unsupported.

The provided `Трек Абрамовщина.kmz` contains doc.kml with 63 points and two icons.
Its API roundtrip is covered by a fixture; 81 offline tests pass, 2 live tests skipped.

## Architecture

KML parser (`processing/kml.py`) -> geometry processor (`geometry.py`) -> DEM
provider (`elevation.py`) -> elevation filter -> metrics calculator (`metrics.py`).
The orchestrator (`service.py`) persists each lifecycle step. Pydantic models
define the public camelCase Route Profile. SQLAlchemy stores the immutable
original KML bytes, original coordinate sequence including KML altitudes, profile,
raw/smoothed DEM samples, calculation segments and processing state.

The existing integer-ID JSON route catalog remains intact. KML tracks have UUIDs
and a separate table because the catalog requires tour attributes that cannot be
inferred from a track. Publication/matching are future workflows.

## Calculations

- WGS84 distances and interpolation use GeographicLib geodesics.
- Only adjacent coincident points are removed from the calculation copy.
  Original data and repeated passes stay intact.
- DEM selection includes global 30 m stations AND every original vertex.
  This preserves short branches and corners. Cumulative distances follow the
  original polyline rather than shortcuts across corners.
- Median smoothing keeps endpoints. It never fills missing values or filters
  across gaps. Both raw and smoothed heights are available.
- 3D length is the sum of `hypot(segment_2d_length, segment_height_change)`.
- Gain/loss and signed slopes use smoothed elevations. Average summary slopes
  are horizontal-distance weighted. Descent percentages are negative.
- Summary slope spans have a configurable minimum baseline (30 m by default).
  The final short tail is included. Per-segment slopes remain available separately.
- Tobler speed is `6 * exp(-3.5 * abs(slope + 0.05))` km/h. Time uses horizontal
  metres converted to kilometres. Total time multiplies moving time by 1.15;
  this rest coefficient is an experimental product assumption, not Tobler's model.
- Missing ANY elevation suppresses all height-dependent aggregate metrics.
  2D distance remains available. No height is replaced by zero.

## Configuration

Settings live in `processing/config.py`; `.env` and environment variables use
the `RP_` prefix. A full parameter snapshot is saved with every processing run.

| Variable | Default | Purpose |
| --- | --- | --- |
| RP_MAX_FILE_BYTES | 5242880 | KML size limit; multipart envelope has an extra 64 KiB budget |
| RP_MAX_GEOMETRY_POINTS | 20000 | Original point limit |
| RP_MAX_SAMPLE_POINTS | 50000 | DEM sample limit; excess becomes partial processing |
| RP_CLOSED_THRESHOLD_M | 50 | Start/end closure threshold |
| RP_GAP_THRESHOLD_M | 1000 | Warning for long original segments |
| RP_SAMPLING_STEP_M | 30 | Regular DEM stations along the polyline |
| RP_SMOOTHING_WINDOW | 3 | Odd median window, 1 disables smoothing |
| RP_SLOPE_BASELINE_M | 30 | Minimum span for summary slopes |
| RP_MIN_ELEVATION_M | -12000 | Lower plausibility bound |
| RP_MAX_ELEVATION_M | 9000 | Upper plausibility bound |
| RP_MAX_ABS_SLOPE | 10 | Profile anomaly bound (dimensionless) |
| RP_REST_COEFFICIENT | 1.15 | Experimental rest multiplier |
| RP_TOBLER_BASE_SPEED_KMH | 6 | Tobler base speed |
| RP_TOBLER_DECAY | 3.5 | Tobler exponential coefficient |
| RP_TOBLER_OFFSET | 0.05 | Tobler optimal downhill offset |
| RP_DEM_BASE_URL | https://api.opentopodata.org/v1 | Provider endpoint |
| RP_DEM_DATASET | srtm90m | Single consistent DEM dataset |
| RP_DEM_BATCH_SIZE | 100 | Points per request, maximum 100 |
| RP_DEM_TIMEOUT_S | 10 | HTTP timeout |
| RP_DEM_ATTEMPTS | 3 | Maximum attempts, including the first |
| RP_DEM_MIN_INTERVAL_S | 1.1 | Minimum interval across requests in the process |
| RP_DEM_RETRY_BACKOFF_S | 1 | Base exponential retry delay |
| RP_DEM_DAILY_REQUEST_LIMIT | 1000 | Process-local daily request budget, including retries |
| RP_LEASE_SECONDS | 300 | Job lease with heartbeat; minimum 120 s |
| RP_ALGORITHM_VERSION | 1.0 | Saved calculation version |

The [public Open Topo Data service](https://www.opentopodata.org/#public-api)
currently allows 100 locations/request, 1 request/second and 1000 requests/day.
The limiter is shared by application requests in ONE process. Run the MVP with
one Uvicorn worker. Its daily counter resets on application restart; it cannot
account for calls made outside this application. Production multi-worker use
needs a shared persistent quota before increasing worker count.
The [API documentation](https://www.opentopodata.org/api/) defines lat/lon input,
ordered responses, null elevations and dataset metadata. Requests validate
these fields and retry network failures, timeouts, HTTP 429/5xx and server errors.

## Lifecycle And Recovery

`PENDING -> PARSING -> GEOMETRY_PROCESSED -> ELEVATION_ENRICHING ->
ELEVATION_PROCESSED -> METRICS_CALCULATING -> READY`.

DEM failures and incomplete/anomalous height data produce
`PARTIALLY_PROCESSED`, preserving the independent 2D result. Other failures
before geometry processing produce `FAILED`. Logs include routeId, step,
errorCode, public errorMessage and durationMs; stack traces stay server-side.

An atomic conditional DB update claims a job and gives it a fresh execution
token. Every result update checks that token. Concurrent retries of the same
active job return its current status without queueing another run. A stale
worker cannot overwrite a newer run. Heartbeats extend the lease during DEM
requests; a recovery scan every 10 seconds picks up pending/expired jobs after
restart. Expired jobs may repeat external DEM requests; result writes are fenced.

No broker or separate service is needed. This is a local MVP rather than a
production distributed job platform. Alembic migrations are still a project
follow-up; the new table is created by the existing startup `create_all` pattern.

## Actual Track Verification

Source: `Трек маршрута Большое Куземкино - Нарвский налив.kml`, whose Document
name is `Трек_КУЗЕМ08-07 234350`. An unchanged copy is in
`tests/fixtures/kuzemkino.kml`.

Actual API processing on 2026-10-11 with public OpenTopoData/srtm90m and defaults:

| Result | Value |
| --- | --- |
| Original points | 191 |
| Adjacent duplicate points | 0 |
| Closed | Yes, start and end exactly match |
| Repeated sections | Yes, retained |
| 2D distance | 12743.092684 m |
| DEM samples | 615 |
| Missing heights | 0 |
| 3D distance | 12747.205886 m |
| Gain / loss | 72 m / 72 m |
| Max ascent / descent | 10% / -10% |
| Moving time | 153.133449 min |
| Time including rest | 176.103466 min |
| Processing status | READY |

These are calculated model estimates, not field measurements. The live DEM has
no exposed immutable dataset version; the profile records this limitation as
`DEM_VERSION_UNPINNED`, while saving the returned elevations for inspection.

Verification: 46 offline tests passed (the opt-in live test is skipped in the
normal suite); the separate live OpenTopoData test also passed. Tests include
the original KML through the API, failed/missing DEM, stale-worker fencing,
concurrent duplicate jobs, streamed upload limits, and sampling at 15/30/60 m.
The UI was checked at desktop 1280 px and mobile 390 px with no horizontal
overflow and with rendered map tiles and elevation graph.

## Limits And Next Steps

- Only KML 2.2 with exactly one LineString; no GPX, KMZ or geometry merging.
- Repeated-section detection recognizes exact coordinate edges in either
  direction. Geometrically overlapping but differently segmented lines are
  retained in distances but may not be flagged as repeated.
- A 30 m query spacing does not improve the underlying SRTM90m raster resolution.
- Median filtering can suppress short real hills. Tests explicitly demonstrate
  `100 -> 150 -> 120` becoming `100 -> 120 -> 120` with window 3; use window 1
  when this loss is unacceptable. Raw values remain accessible.
- Public DEM data/availability may change. Strict reproducibility requires a
  pinned local DEM or replay of saved raw heights.
- Imported KML altitudes and modes are preserved but not used in DEM metrics;
  different vertical datums are never mixed.
- READY is completion of calculations, not confirmation of safety/accessibility.
- Future work: persistent shared quotas, versioned local DEM, Alembic migrations,
  OSM enrichment and catalog publication. Matching/LLM are outside this module.

Primary references: [OGC KML](https://www.ogc.org/standards/kml/),
[GeographicLib](https://geographiclib.sourceforge.io/html/python/code.html),
[Tobler's original 1993 report](https://escholarship.org/uc/item/05r820mz).
# GPX Import

The existing multipart import accepts GPX 1.0/1.1 in addition to KML/KMZ.
GPX is detected by its XML root or .gpx filename; gpxpy >=1.6,<2 parses a tree
first validated by defusedxml (no DTD/entities/external references).
Supported geometry: one track with one segment, or one route. Waypoints do not
become track geometry. Multiple tracks/routes or disconnected segments are
rejected rather than joined with fictitious connectors.
Point order, repeats, optional elevation and original bytes are preserved.
Times/extensions remain in the original download; they do not automatically
become actual completion time or confirmed capability evidence.
DEM, metrics, OSM, maps and reprocessing use the existing pipeline.
Source downloads use application/gpx+xml and a .gpx filename.

