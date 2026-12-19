# Matching Engine MVP 1.0.3

Current MVP scope: obstacle assessment is disabled (`osmObstaclesEnabled: false`).
OSM candidates, reviews, manual technicalObstacles and excludedObstacles do not
affect matching. Saved data remains intact; forms and map markers are hidden,
and obstacle-review writes return 410. Terrain/navigation checks remain active.
Results explicitly do not assess obstacles or certify safety. The older obstacle
workflow below is retained as historical implementation documentation, not active
MVP behavior. Surface diagnostics and map matching remain enabled.

Deterministic personal matching for one-day walking routes in Saint Petersburg
and Leningrad Oblast. It is not universal route difficulty, medical clearance,
a probability of completion or a safety guarantee. No ML, LLM, geocoding,
network calls, elevation calculations or capability/history mutations occur
inside the evaluator.

## Workflow

1. Fill `/profile`, including the optional **comfortable** elevation range if known.
   Maximum historical elevation is deliberately not substituted for comfortable gain.
2. Open the track's **Сведения для подбора** at `/tracks/{uuid}/requirements`.
   Record activity, region, days, access, availability, navigation, route type,
   reviewed terrain/obstacles, review date and source note.
3. Open `/matching`, specify hard limits and preferences, select tracks and evaluate.
4. Read the ranked main list or switch to verification/excluded results.

Existing tracks are not silently marked accessible or obstacle-free. No working
route has been given fabricated review metadata. UNKNOWN defaults normally yield
NEEDS_VERIFICATION until actual source data is supplied. A water route is excluded
as soon as its activity is explicitly recorded as WATER; route names are not classifiers.

The interface uses the existing local profile `local`. API user IDs remain strings
to match Capability Profiling (the requirement's UUID user identity is a future auth
integration concern). UUID route IDs reference processed tracks, not integer tours.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/matching/rules` | Validated versioned rules and SHA-256 |
| GET | `/api/v1/matching/metrics` | Process-local operational counters |
| GET / PUT | `/api/v1/users/{id}/matching-options` | Separate constraints/preferences/navigation declaration |
| POST | `/api/v1/users/{id}/matches` | Evaluate 1-100 UUID routes |
| GET / PUT | `/api/v1/routes/{uuid}/matching-requirements` | Curated route facts, independent of original geometry |

Example request:

```json
{
  "routeIds": ["90689673-ef34-4b81-99da-c77b182485f2"],
  "options": {
    "constraints": {
      "maxDistanceKm": 15,
      "maxDurationH": 6,
      "excludedObstacles": ["FORD"]
    },
    "preferences": {"routeTypes": ["LOOP"]},
    "navigationExperience": "UNKNOWN"
  }
}
```

Omit options to use saved settings. An override applies only to this evaluation.
It does not modify the profile or saved preferences. Duplicate route IDs are
deduplicated; invalid UUIDs, empty/oversized batches and invalid settings return 422.
Missing or malformed individual route records return an unranked error result,
without cancelling other route evaluations. Missing user profile returns 404.

Results include matchingVersion, rulesHash, profileVersion, optionsVersion,
optionsHash, evaluatedAt, per-route input versions, constraint and skill checks,
dimensions/ratios, confidence reasons, historical evidence, explanation/ranking
factors and recommendedRouteIds. Unranked routes have rank:null.

Reproducibility identity includes the evaluation date, full capability/history
snapshot, settings hash, processing profile hash/token, requirements version,
OSM published version and rule hash. Date is an explicit core input, not a hidden
clock dependency. Identical inputs produce identical results. Elapsed timing
is logged/aggregated separately, never included in matching output.

## Mandatory Eligibility

Every check is PASS / FAIL / UNKNOWN. FAIL takes precedence over UNKNOWN.
Failure produces EXCLUDED before any physical calculations. Unknown critical
facts produce NEEDS_VERIFICATION; available physical dimensions may be shown
as diagnostics but do not qualify the route for ranking.

Mandatory MVP gates: WALKING, supported region, exactly one day, OPEN,
PUBLIC access (or PERMIT_REQUIRED with user opt-in), current curator review.
SEASONAL is UNKNOWN, not automatically open. Default review freshness is 365 days,
an explicit pilot policy. Permission opt-in does not assert that a permit has been obtained.

User gates: maximum distance, total duration, gain; excluded obstacles/terrain.
Zero maximum elevation is valid; missing values for a specified hard limit are UNKNOWN.
Limits and preferences are stored separately from capability, with independent versions.

For terrain/obstacles, null means unreviewed and [] means a reviewed empty list.
The editor never converts an unreviewed list into [] implicitly.
Only published OSM snapshots are read. A confirmed on-route obstacle is positive
evidence even if the full list is unknown. Nearby objects without occurrences
are ignored. Non-rejected, unverified on-route obstacles and unknown water crossings
remain candidates: they cannot prove a ford exists, but cannot satisfy a no-ford
constraint either. Empty OSM obstacle output does not prove absence.

## Physical Matching

Dimensions are distance2D / 1000, DEM gain, estimatedTotalTimeMin / 60.
Time includes Route Processing's rest multiplier and is labelled accordingly.
Using total time versus the user's active-walking declaration is deliberately
conservative; no personalized speed or recalculation is performed.

Ranges retain both endpoints: ratioMin=route/max; ratioMax=route/min.
The conservative category comes from ratioMax, never from the midpoint.
Zero lower bound leaves ratioMax undefined and status UNKNOWN. An open upper
bound retains a defined conservative endpoint and explicit uncertainty. Missing
values remain unknown. Numerical overflow retains SIGNIFICANTLY_ABOVE without
serializing infinity as a numeric ratio.

Per-dimension default thresholds: <=1 MATCH; <=1.2 SLIGHTLY_ABOVE; <=1.5 ABOVE;
larger SIGNIFICANTLY_ABOVE. Config is `matching/rules.json`, validated by Pydantic
and included in installed package data. These are pilot hypotheses, not validated
physiological limits. Changes require a matchingVersion bump; rulesHash also
detects accidental same-version edits.

Overall physical result uses the worst known category, with no weighted averaging.
Significant excess cannot be offset by excellent other dimensions or preferences.
Some known excess can produce ABOVE_USUAL_LOAD with partial-data warnings; a clean
MATCH requires all three dimensions known. Otherwise an all-within/unknown result
is INSUFFICIENT_DATA, not fabricated positive assurance.

## Skills And Terrain

Rocky sections, steep descents, fords and declared marked/unmarked trail requirements
map to the existing technical-skill fields. Confirmed YES -> CONFIRMED; declared NO
without contrary confirmation -> INSUFFICIENT; otherwise NOT_CONFIRMED.
Required navigation for unmarked/difficult routes is similarly not confirmed by a
mere YES declaration. Confirmed absence yields SIGNIFICANTLY_ABOVE; missing critical
skill evidence yields INSUFFICIENT_DATA. Physical fitness cannot offset either.

Forest/mountain experience is checked and exposed as noncritical declared experience.
Unknown route terrain, obstacle completeness or navigation prevents claiming that
special requirements are known to be absent. Capability Profiling currently never
sets independently confirmed technical skills; this matcher does not invent them.
A future trusted verification source can supply such evidence through the domain
contract, not a public "trust me" switch in the match request.

## History Policy

History is read, never rewritten. Complete valid RPE 1-3 observations are positive;
RPE 4-5 are heavy; incomplete physical-fatigue hikes are adverse. Other incomplete
results (weather/time/navigation/etc.) are not evidence of physical inability.
This resolves FR-048's apparent conflict with FR-051 by allowing the explicit
physical-fatigue exception to the completed-only rule.

Similarity is RMS of normalized differences over available distance/gain/duration
dimensions, with configured epsilon (0.1 km / 10 m / 0.1 h). Default maximum difference
is 0.2 and nearest-history limit is 3. Recency prioritizes <=3, <=12, <=24 calendar
months; older records remain visible but do not confirm current capability.
Adverse comparable records remain visible even if the first three neighbors are positive.
Terrain and critical obstacle compatibility are required for positive confirmation.
Incomplete dimensional tuples can be displayed but cannot raise confidence.

v1 supports history evidence, contradictions and conservative downward adjustment:
recent comparable heavy/fatigue evidence changes an otherwise MATCH result to
ABOVE_USUAL_LOAD. It **does not automatically raise comfortable thresholds or promote
an above-usual/significant route based on positive history**. More ambitious positive
category adjustment remains a separately validated v1.1 policy. Independent maxima
from different hikes are never combined into a synthetic observation.

## Confidence And Ranking

Confidence means data sufficiency, not success probability. No relevant history
means LOW. Complete compatible recent self-reported positive history can yield
MEDIUM if there are no conflicts, unknown critical requirements or route warnings.
HIGH requires at least three independently verified recent comparable observations.
Current public completion inputs remain UNVERIFIED, so real MVP history cannot reach
HIGH by simply uploading a KML or selecting an existing track. Interval category
ambiguity, partial physical data or conflicting observations keeps confidence LOW.

Main list contains only ELIGIBLE MATCH and ABOVE_USUAL_LOAD results. Sort by category,
preference matches, confidence, then stable UUID. Preference score is number of
matching route type/region/terrain fields. Excluded, verification, insufficient-data
and significant-excess results retain reasons but never receive a recommendation rank.
Structured factors include route/reference values and units where applicable.
An Explanation Service can format these facts but cannot change decisions.

Questionnaire reference provenance is SELF_DECLARED. The current Capability store
does not retain a separate acquisition timestamp for each answer; obtainedAt remains
null with acquisitionDateKnown:false. lastProfileUpdateAt is exposed separately and
is never mislabelled as the date of obtaining a particular ability. Exact per-answer
dates need a future questionnaire audit/history migration. Undocumented curator
source notes keep route quality warnings and cannot raise confidence to MEDIUM/HIGH.

## Storage, Operations And Limits

New SQLAlchemy tables: user_matching_options, matching_route_requirements.
Optimistic version checks prevent lost concurrent updates (409 + retry). At the end
of evaluation capability/options versions are checked again to avoid mixing stale
versions with concurrently updated history. Existing route geometry, DEM metrics,
capability answers and completion records are untouched
by matching. API preparation uses batched DB reads and no external service calls.

Process-local counters expose requests, routes, errors, cumulative/max latency and
status counts; structured logs contain counts/timing, not personal answers.
Metrics reset on restart and are not a distributed production observability stack.

Auth and curator permissions are not implemented. Keep server on localhost; before
publication add authenticated identity, ownership, curator roles and audit/retention
controls. A user-entered source/date is not independent access verification.
The source code still needs production migrations instead of startup create_all.

## Verification

36 new tests cover ME-AT-001 through 015, interval/threshold boundaries, scope,
missing data, constraints, skills, history/RPE/recency, conflict retention, stable
ranking, provenance, versioning, malformed-route isolation, validation and no mutations.
Complete offline suite: 148 passed, 2 opt-in external tests skipped.

Local core benchmark: 20 batches of 100 prepared routes with 10 historical records,
including serialization, measured p95 about 16 ms on this Mac (target <500 ms).
This is a synthetic core benchmark, not an HTTP/database production-load claim.
Browser smoke checks use a separate database copy; fabricated test reviews are never
written into the user's working database. Desktop and mobile layouts are checked.
# Уточнение правил 1.0.1

Заявленный положительный опыт учитывается как `DECLARED`, не как `CONFIRMED`.
Он допускает предварительное физическое соответствие с LOW confidence;
UNKNOWN по требуемому навыку по-прежнему даёт INSUFFICIENT_DATA, NO — несоответствие.
Это также относится к заявленному опыту ориентирования. История не превращает
DECLARED в независимое подтверждение автоматически.

Непроверенные OSM-кандидаты не входят в список доказанных требований к навыкам.
Они дают отдельный фактор UNVERIFIED_ROUTE_OBSTACLE и NEEDS_VERIFICATION
(если маршрут уже EXCLUDED, исключение сохраняется). Ответ YES в анкете не
устраняет необходимость проверить препятствие. Ручной пустой список препятствий
не удаляет OSM-кандидата. Механизм документированного разрешения кандидатов
добавлен в 1.0.2.

В UI указаны конкретные навыки и ссылка на раскрываемый раздел технического опыта.

## Проверка препятствий 1.0.2

В сведениях маршрута добавлена проверка OSM-объектов на треке:
CONFIRMED / REJECTED / UNRESOLVED с обязательными датой и основанием.
POST /api/v1/routes/{id}/obstacle-reviews. GET matching-requirements возвращает
osmObstacles с решением и историей. Решения append-only в таблице
matching_obstacle_reviews; исходный enrichment snapshot не изменяется.
Применяются решения для той же версии OSM и fingerprint объекта/occurrences,
не старше 365 дней. Новый OSM-расчёт требует повторной проверки.
REJECTED снимает только конкретную OSM-находку, не ручные требования;
CONFIRMED добавляет препятствие, включая брод из UNKNOWN_WATER_CROSSING;
UNRESOLVED оставляет необходимость проверки. ID решений включены в provenance.
Это локальный кураторский MVP без авторизации, не публичная модерация.

