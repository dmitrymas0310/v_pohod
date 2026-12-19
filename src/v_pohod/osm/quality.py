import math

from v_pohod.osm.schemas import OSMError


def validate_quality(segments, surfaces, obstacles, occurrences, total, config, warnings):
    statuses = {
        status: math.fsum(s.distance_m for s in segments if s.match_status == status)
        for status in ("MATCHED", "AMBIGUOUS", "UNMATCHED")
    }
    if not math.isclose(math.fsum(statuses.values()), total, abs_tol=1e-5):
        raise OSMError("MAP_MATCHING_FAILED", "Нарушен баланс дистанции.")
    cursor = 0
    for segment in segments:
        if (
            not math.isclose(segment.start_distance_m, cursor, abs_tol=1e-5)
            or segment.distance_m <= 0
        ):
            raise OSMError("MAP_MATCHING_FAILED", "Участки имеют разрывы или неверный порядок.")
        cursor = segment.end_distance_m
    known_segments = {segment.segment_id for segment in segments}
    known_obstacles = {obstacle.id for obstacle in obstacles}
    if any(
        o.segment_id not in known_segments or o.obstacle_id not in known_obstacles
        for o in occurrences
    ):
        raise OSMError("OBSTACLE_VALIDATION_FAILED", "Нарушены связи прохождений препятствий.")
    notices = set(warnings)
    coverage = statuses["MATCHED"] / total
    if coverage < config.minimum_matching_coverage:
        notices.add("LOW_MAP_MATCHING_COVERAGE")
    if statuses["AMBIGUOUS"]:
        notices.add("AMBIGUOUS_MATCH")
    if surfaces["surfaces"]["coverage"] < 1 - 1e-8:
        notices.add("UNKNOWN_SURFACE")
    unverified = sum(o.verification_status not in ("VERIFIED", "REJECTED") for o in obstacles)
    unknown_water = sum(o.type == "UNKNOWN_WATER_CROSSING" for o in obstacles)
    if unverified:
        notices.add("UNVERIFIED_OBSTACLE")
    if unknown_water:
        notices.add("UNKNOWN_WATER_CROSSING")
    review = bool(
        statuses["AMBIGUOUS"] or unverified or coverage < config.minimum_matching_coverage
    )
    incomplete = (
        statuses["UNMATCHED"] > 1e-5
        or any(
            surfaces[k]["coverage"] < 1 - 1e-8 for k in ("surfaces", "sacScale", "trailVisibility")
        )
        or bool(notices)
    )
    data_status = "REVIEW_REQUIRED" if review else "PARTIAL" if incomplete else "COMPLETE"
    return {
        "mapMatching": {
            "matchedDistanceM": statuses["MATCHED"],
            "ambiguousDistanceM": statuses["AMBIGUOUS"],
            "unmatchedDistanceM": statuses["UNMATCHED"],
            "coverage": coverage,
        },
        **surfaces,
        "obstacles": {
            "totalUnique": len(obstacles),
            "totalOccurrences": len(occurrences),
            "unverifiedCount": unverified,
        },
        "quality": {
            "osmDataStatus": data_status,
            "requiresReview": review,
            "mapMatchingCoverage": coverage,
            "surfaceCoverage": surfaces["surfaces"]["coverage"],
            "trailVisibilityCoverage": surfaces["trailVisibility"]["coverage"],
            "sacScaleCoverage": surfaces["sacScale"]["coverage"],
            "unmatchedDistanceM": statuses["UNMATCHED"],
            "unverifiedObstaclesCount": unverified,
            "potentialWaterCrossingsCount": unknown_water,
        },
        "warnings": sorted(notices),
    }
