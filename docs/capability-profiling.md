# Capability Profiling MVP

Independent component for the questionnaire and observed hiking experience.
It does not calculate route suitability, rank routes, produce a fitness score,
or determine medical fitness. Matching Engine remains a separate future component.

## UI And API

`/profile` is a local, single-profile interface using user ID `local`.
The API supports separate user IDs (1-80 ASCII letters, digits, `_`, `-`):

| Method | Path after `/api/v1/users/{userId}` | Operation |
| --- | --- | --- |
| POST | `/capability-profile` | Create from questionnaire, 201 |
| GET | `/capability-profile` | Read current derived profile |
| PUT | `/questionnaire` | Replace declaration, preserve history |
| POST | `/capability-profile/recalculate` | Re-evaluate and increment version |
| POST | `/completions` | Register event, 201; identical replay, 200 |
| GET | `/completions` | Read non-deleted history |
| PUT | `/completions/{completionId}` | Correct feedback |
| DELETE | `/completions/{completionId}` | Remove from observations, 204 |

Routes reference the UUID Route Processing store, not integer catalog IDs.
READY and PARTIALLY_PROCESSED tracks are accepted; unavailable route metrics stay null.

**No authentication exists in this MVP.** User IDs separate records but are not
authorization. Bind to localhost only. Add authenticated identity, ownership
checks, CSRF protection and retention/deletion policies before public deployment.
Do not interpret a selected uploaded route as independently verified evidence
that this person actually traversed it, or that its activity was pedestrian.
Only walking completions belong in this component; an activity-type registry
and enforcement are still needed before accepting mixed-activity datasets.

## Questionnaire

Eight required categories map to explicit ranges. `OVER_20`, `OVER_8`,
`OVER_1000`, `OVER_15` and `5_PLUS` preserve an open upper bound (`max: null`),
not a manufactured point estimate. Lower boundaries are category boundaries,
not measured values. Unknown experience is null, never zero.

Additional optional fields: comfortableElevationM, maxDistanceKm, maxDurationH,
terrainExperience, technicalSkills. Ranges require finite, nonnegative values
and min <= max. The eight-question form exposes technical declarations in a
disclosure, and comfortable elevation has a separate optional range disclosure;
other optional fields remain available via API and are preserved
when editing the questionnaire in UI.

For 3-4 / 5+ consecutive days, `maxConsecutiveDays` stays null and
`consecutiveDaysRange` retains the answer. Scalar/range provenance is
QUESTIONNAIRE. No maximum of independent observed dimensions is combined into
a synthetic comfortable route.

## Completion Example

```json
{
  "eventId": "fb50b18a-b538-4d20-b30b-f502b27c8e17",
  "routeId": "be2c7cbb-1d33-4a6c-ba8a-b09491caf4f3",
  "completedAt": "2026-10-11",
  "completionStatus": "COMPLETED",
  "perceivedExertion": 2,
  "hardestFactors": ["ELEVATION"],
  "talkTest": "EASY_CONVERSATION",
  "completionReason": null,
  "nextLoadPreference": "SAME",
  "actualMetrics": {
    "distanceKm": 2.8,
    "elevationGainM": 19,
    "durationH": 1,
    "terrainTypes": ["FOREST"]
  },
  "actualTrackId": null
}
```

Incomplete results require a reason, including UNKNOWN. Completed results
must not carry a non-completion reason. Future completion dates are rejected.
RPE is an integer 1-5, a product scale, not the original Borg scale.
Talk test and next-load preference are stored, not used as capability proof.

Planned metrics are a snapshot from Route Processing. Planned duration is
explicitly ESTIMATED_WALKING_TIME. Actual metrics are separately recorded with
USER_FEEDBACK field provenance. Optional actualTrackId replaces only distance
and elevation with a snapshot from that user-supplied processed track; it never
sets actual duration from Tobler time. Provenance is USER_SUPPLIED_TRACK and
pathVerification remains UNVERIFIED. Missing actual metrics stay null even for
a declared complete traversal. Original user-reported metrics are also returned
as reportedMetrics so editing subjective feedback does not replace snapshots.
Technical skills always separate declared YES/NO/UNKNOWN from confirmed UNKNOWN.
No automatic technical confirmation is implemented without reliable path evidence.

## Deterministic Rules

- Completed RPE 1-2: COMFORTABLE.
- Completed RPE 3: MODERATE, included in comfortableObservations.
- Completed RPE 4-5: HIGH_LOAD, never changes declared comfortable ranges.
- Partial/not completed due to physical fatigue: PHYSICAL_DIFFICULTY.
- Other incomplete results: INCONCLUSIVE, retained only in history.

Each observation preserves the entire tuple of actual parameters, planned
snapshot, RPE, classification, sources and date. Recalculation derives groups
from current history, so corrections and deletions cannot leave stale aggregates.

Recency uses calendar months with month-end clamping: <=3 months RECENT,
>3 to <=12 CURRENT, >12 to <=24 HISTORICAL, older OUTDATED.
Old observations remain in history. Categories are evaluated at read time;
consumers must consider evaluatedAt as well as profileVersion when caching.

## Pilot Decisions

Status: version 1 INITIAL; the first completion at version 2 OBSERVED;
subsequent changes UPDATED. Deleting all completions does not reset the version.

Completeness: no active completions LOW; otherwise MEDIUM; HIGH requires
at least `CP_HIGH_COMPLETENESS_MIN_OBSERVATIONS` (default 3) complete hikes
within 12 calendar months with known actual distance, gain and duration.
HIGH includes high-load hikes because completeness is not comfortable ability.
This threshold is a provisional pilot rule, exposed in metadata, not a validated
measure of preparation or recommendation confidence.

## Storage And Consistency

SQLAlchemy tables capability_profiles and route_completions are created at startup.
Profile version uses optimistic compare-and-swap; concurrent mutations roll back
with 409 and can be retried. History mutations and version increments commit in
one transaction. Unique (userId,eventId) guarantees no duplicate event. Distinct
hikes on the same route must use distinct event IDs. Reusing an event ID with a
different payload returns 409. A concurrent identical replay may initially return
409, then 200 on retry after the winner commits.

Deletion excludes the row from history and derived groups but keeps an internal
tombstone and original request for replay detection. Replaying a deleted event
returns deleted:true, does not resurrect it or increment version. This is an
MVP error-correction mechanism, not an implementation of personal-data erasure.
Original planned metrics are preserved when editing feedback after reprocessing.

## Verification

`tests/test_capability.py` covers AC-01 through AC-12, range preservation,
classification, null actual values, provenance, recency boundaries, edits,
deletions, idempotency, conflicts, user record isolation and optimistic locking.
Browser smoke verification uses a separate copy of the database, not fake
answers inserted into the user's working profile.
