# OSM Enrichment

## Architecture

`osm/` extends existing KML Route Processing without a separate service.
Geometry is validated before each independent branch. DEM failures do not block
OSM; OSM failures do not modify elevation, time, original KML or coordinates.

The pipeline is Overpass acquisition -> Valhalla pedestrian `trace_attributes`
with `shape_match=map_snap` -> matching validation -> surface normalization ->
explicit obstacles and `WaterCrossingDetector` -> quality validation.

Local spatial operations use Shapely and a pyproj AEQD projection. All segment
distances and distribution denominators remain original WGS84 2D traversal
distances. Sampling retains original vertices, returns and loops. Matching is
batched with one overlapping point; each traversal interval is stored in order.
Returned Valhalla edge geometry is diagnostic, never a replacement track.

Matched intervals must preserve edge order, continuity, deviation and path-length
bounds. Way boundaries, restricted foot access, missing source ways and plausible
parallel alternatives are treated conservatively. AMBIGUOUS/UNMATCHED intervals
have UNKNOWN surface. Raw OSM tags are separate from normalized attributes.

SQLite stores `route_enrichment_state`, `route_enrichment_runs` and
`osm_query_cache`; versioned run JSON contains objects, raw matching responses,
segments, obstacles and occurrences. Stable UUID5 identifiers avoid duplicate
objects within results. Prior snapshots intentionally remain in history.
CAS state claims, execution tokens, leases and startup recovery prevent a stale
worker from publishing over a newer run. Results switch atomically only after
successful validation. Repeated POST during active work returns that same run.

## Configuration

Settings are environment variables or `.env` entries prefixed `OSM_`.

| Variable suffix | Default | Meaning |
| --- | --- | --- |
| OVERPASS_URL | https://overpass-api.de/api/interpreter | Overpass endpoint |
| VALHALLA_URL | https://valhalla1.openstreetmap.de | Valhalla base URL |
| ALLOWED_HOSTS | overpass-api.de,valhalla1.openstreetmap.de | Exact hostname allowlist |
| SEARCH_BUFFER_M | 100 | OSM acquisition corridor buffer |
| TILE_SIZE_M / MAX_TILES | 10000 / 32 | Bounded query tiling |
| TIMEOUT_S / QUERY_TIMEOUT_S | 45 / 30 | HTTP and Overpass query timeout |
| ATTEMPTS / RETRY_BACKOFF_S | 3 / 1 | Bounded exponential retry |
| MIN_INTERVAL_S | 1 | Process-local per-host request interval |
| CACHE_TTL_S | 86400 | Persistent Overpass query cache TTL |
| MAX_RESPONSE_BYTES | 16777216 | Streamed response size limit |
| MAX_OBJECTS / MAX_OBJECT_POINTS | 30000 / 50000 | Geometry resource limits |
| MATCHING_STEP_M | 20 | Matching sample step plus original vertices |
| MAX_TRACE_POINTS / TRACE_BATCH_SIZE | 16000 / 2000 | Trace limits |
| MAX_DEVIATION_M | 30 | Initial engineering tolerance, not a standard |
| MAX_PATH_LENGTH_RATIO | 1.5 | Reject implausible detours and shortcuts |
| AMBIGUITY_MARGIN_M | 5 | Conservative parallel-way ambiguity margin |
| OBSTACLE_SEARCH_BUFFER_M | 15 | Nearby point candidate search |
| CROSSING_TOLERANCE_M | 3 | Passage tolerance and adjacent hit deduplication |
| MINIMUM_MATCHING_COVERAGE | 0.8 | Low-coverage review threshold |
| LEASE_SECONDS / ALGORITHM_VERSION | 300 / 1.1.0 | Recovery and provenance |

Re-enrichment can reuse still-fresh cached data. Set `OSM_CACHE_TTL_S=0` before
starting a new run to request refreshed OSM data; previous runs remain unchanged.
Changing endpoints also requires updating the allowlist. Only public HTTPS
endpoints on port 443 are supported; local endpoints are deliberately rejected.

The macOS system Python 3.9 in this workspace uses LibreSSL 2.8.3 and cannot
negotiate TLS with the default Valhalla host. `.venv-modern` uses Python 3.12.14
and OpenSSL 3.5.8; certificate validation stays enabled. Use that environment
for this machine's server and live tests. Offline tests pass on both runtimes.

## Result Semantics

`osmEnrichment.result` contains `mapMatching`, `surfaces`, `sacScale`,
`trailVisibility`, `obstacles`, `quality`, source metadata and warnings.
Coverage is known length divided by full original distance, not confidence.
`status` describes execution; `quality.osmDataStatus` is COMPLETE, PARTIAL,
REVIEW_REQUIRED or FAILED. A successful run can require review.

Obstacles retain tags and geographic relation CROSSED/NEARBY. Nearby candidates
have no occurrence. Repeated passages refer to one object. OSM-based passage
evidence does not verify present-day conditions: objects remain UNVERIFIED or
REVIEW_REQUIRED, without fabricated `lastVerifiedAt`.

Unknown water crossings are never inferred to be fords. Bridge evidence must
belong to the matched way and intersect the water geometry. Tunnel and explicit
numeric layer differences can establish grade separation. Coincident water
lines alone are not crossings. Flooding, seasonality and current access remain
unknown. No objects found does not mean a safe or obstacle-free route.

## Verification Report, 2026-10-11

The original user KML is retained in `tests/fixtures/kuzemkino.kml`:
191 coordinates, closed route with repeats, original distance 12743.092684 m.

Live run of route `90689673-ef34-4b81-99da-c77b182485f2`, version 2:

| Measure | Observed result |
| --- | --- |
| OSM objects | 32 |
| Matched length | 12022.237192 m (94.3432%) |
| Ambiguous length | 522.593609 m |
| Unmatched length | 198.261884 m |
| SAND | 7745.603304 m (60.7828%) |
| UNKNOWN surface | 4997.489380 m (39.2172%) |
| SAC / visibility coverage | 0% / 0%, not inferred |
| Obstacles / occurrences | 0 / 0 in retrieved data |
| Quality | REVIEW_REQUIRED |
| Original DEM metrics | Unchanged: 3D 12747.21 m, gain/loss 72/72 m |

Valhalla `/status` confirmed version `3.9.1-34639a3`, `trace_attributes`, and
tileset timestamp `1791742349`. Raw response format and pedestrian matching
were exercised successfully. Run 1 failed on old-runtime TLS and remains in
history. Run 2 successfully published after switching runtime. Public data can
change; these numbers are observations, not permanent expected live values.

Offline tests exercise exact/shifted tracks, parallel ambiguity, missing ways,
returns, self-crossing loops, batch boundaries, original KML balance, unknown and
mixed surfaces, repeated fords, nearby ford/bridge rejection, steps, wetland,
water crossings, bridge/tunnel/layer evidence, caching, resource limits, retries,
API/profile integration, concurrent claims and stale-worker publication fencing.
The complete offline suite passed 72 tests; two external-source tests are opt-in.
Desktop UI was inspected with the real result. Field verification, production
load testing, multi-worker shared limits and a regional PostGIS deployment have
not been performed.

```bash
source .venv-modern/bin/activate
pytest -q
RUN_LIVE_OSM=1 pytest -q -m live_osm
```

## Limits And Deployment

Use one worker with public providers: rate limiting is process-local, not a
distributed quota. Public Overpass/Valhalla are best-effort MVP dependencies,
not production SLAs. Antimeridian routes are explicitly unsupported, very long
routes are bounded, unsupported relation geometry emits a warning. Missing
ways are not replaced with nearby roads. A source-way boundary inside one sample
interval is conservatively ambiguous; network version differences remain possible.

URL configuration is admin-only; HTTPS, exact host allowlisting, public DNS/IP
checks, no credentials, no redirects, no environment proxy and response limits
reduce SSRF risk. DNS checks do not pin the subsequent connection's IP; production
must additionally enforce egress rules against DNS rebinding. There is no auth
or per-user API quota yet; do not expose this local MVP publicly as-is.
Tables currently use `create_all`; Alembic migrations remain future work.

OSM attribution and ODbL provenance are exposed in API and UI. Public releases
need a licensing review for their actual database/publication model.

## Primary References

- [Valhalla Map Matching](https://valhalla.github.io/valhalla/api/map-matching/)
- [Overpass QL](https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_QL)
- [OSM SAC scale](https://wiki.openstreetmap.org/wiki/Key:sac_scale)
- [OSM Attribution](https://osmfoundation.org/wiki/Attribution_Guidelines)
# Surface Diagnostics UI

MVP scope update: obstacle detection is disabled by default with
OSM_OBSTACLE_DETECTION_ENABLED=false (algorithm 1.2.0). Existing published
snapshots remain immutable. The UI omits obstacle markers/lists and obstacle-only
quality warnings; surface coverage and geometry diagnostics remain available.

Track detail maps show diagnostic overlays from the published OSM snapshot only.
Unknown distance is classified as unmatched, ambiguous, missing surface tag,
unsupported raw surface, or missing matched OSM object. Checkbox filters control
both map layers and interval rows. Selecting a row fits the corresponding geometry
and opens a popup with distance along the track, length, way IDs and raw values.
Adjacent intervals of the same reason merge only if geometry and route distance
are contiguous; repeated passes remain ordered. Original geometry and snapshots
are not edited, and reported coverage is not increased by this visualization.

