from __future__ import annotations

import math
from datetime import date

from v_pohod.capability.service import subtract_months
from v_pohod.matching.config import Rules, rules
from v_pohod.matching.schemas import DimensionMatch, MatchingOptions, MatchResult

CATEGORIES = ["MATCH", "SLIGHTLY_ABOVE", "ABOVE", "SIGNIFICANTLY_ABOVE"]
DIMENSIONS = {
    "distance": ("distanceKm", "comfortableDistanceKm", "km"),
    "elevation": ("elevationGainM", "comfortableElevationM", "m"),
    "duration": ("estimatedDurationH", "comfortableDurationH", "h"),
}
SKILL_FIELDS = {
    "MARKED_TRAIL": "markedTrailsExperience",
    "UNMARKED_TRAIL": "unmarkedTrailsExperience",
    "ROCKY": "rockyTerrainExperience",
    "STEEP_DESCENT": "steepDescentExperience",
    "FORD": "fordCrossingExperience",
}


def category(ratio: float, thresholds):
    for value, label in (
        (thresholds.match, "MATCH"),
        (thresholds.slightly_above, "SLIGHTLY_ABOVE"),
        (thresholds.above, "ABOVE"),
    ):
        if ratio <= value + 1e-12:
            return label
    return "SIGNIFICANTLY_ABOVE"


def dimension(value, reference, name, config: Rules):
    result = DimensionMatch(
        status="UNKNOWN",
        route_value=value,
        user_reference_value=reference,
        unit=DIMENSIONS[name][2],
        uncertainty=True,
    )
    if value is None or not reference:
        return result
    low, high = reference.get("min"), reference.get("max")
    if high is not None and high > 0:
        result.ratio_min = value / high
    if low is not None and low > 0:
        result.ratio_max = value / low
    overflow = result.ratio_max is not None and not math.isfinite(result.ratio_max)
    if result.ratio_min is not None and not math.isfinite(result.ratio_min):
        result.ratio_min = None
    if overflow:
        result.ratio_max = None
        result.status = "SIGNIFICANTLY_ABOVE"
        result.possible_categories = ["SIGNIFICANTLY_ABOVE"]
        return result
    categories = []
    for ratio in (result.ratio_min, result.ratio_max):
        if ratio is not None:
            label = category(ratio, config.thresholds[name])
            if label not in categories:
                categories.append(label)
    result.possible_categories = categories
    # A zero lower boundary leaves the conservative endpoint undefined.
    if result.ratio_max is None:
        return result
    result.status = category(result.ratio_max, config.thresholds[name])
    result.uncertainty = result.ratio_min is None or len(categories) > 1
    if high == low:
        result.ratio = result.ratio_max
    return result


def factor(code, route_value=None, user_reference_value=None, unit=None, impact="UNCERTAINTY"):
    return {
        "code": code,
        "routeValue": route_value,
        "userReferenceValue": user_reference_value,
        "unit": unit,
        "impact": impact,
    }


def eligibility(route: dict, options: MatchingOptions, today: date, config: Rules):
    checks = []

    def check(code, value, wanted, state):
        checks.append(
            {
                "code": code,
                "routeValue": value,
                "userReferenceValue": wanted,
                "status": state,
                "critical": True,
            }
        )

    def enum_check(code, value, allowed, unknown="UNKNOWN"):
        check(
            code,
            value,
            sorted(allowed),
            "UNKNOWN"
            if value is None or value == unknown
            else "PASS"
            if value in allowed
            else "FAIL",
        )

    enum_check("WALKING_ONLY", route["activity"], {"WALKING"})
    enum_check("MVP_REGION", route["region"], {"SAINT_PETERSBURG", "LENINGRAD_OBLAST"})
    check(
        "ONE_DAY_ONLY",
        route["durationDays"],
        1,
        "UNKNOWN"
        if route["durationDays"] is None
        else "PASS"
        if route["durationDays"] == 1
        else "FAIL",
    )
    check(
        "ROUTE_AVAILABILITY",
        route["routeStatus"],
        "OPEN",
        "PASS"
        if route["routeStatus"] == "OPEN"
        else "FAIL"
        if route["routeStatus"] == "CLOSED"
        else "UNKNOWN",
    )
    access = route["access"]
    check(
        "ROUTE_ACCESS",
        access,
        "PUBLIC" if not options.constraints.allow_permit_required else "PUBLIC_OR_PERMIT",
        "PASS"
        if access == "PUBLIC"
        or (access == "PERMIT_REQUIRED" and options.constraints.allow_permit_required)
        else "UNKNOWN"
        if access == "UNKNOWN"
        else "FAIL",
    )
    review = route["reviewedAt"]
    current = (
        review is not None
        and 0 <= (today - date.fromisoformat(review)).days <= config.route_review_max_age_days
    )
    check(
        "ROUTE_REVIEW_CURRENT",
        review,
        config.route_review_max_age_days,
        "PASS" if current else "UNKNOWN",
    )
    limits = (
        ("DISTANCE_LIMIT_EXCEEDED", "distanceKm", options.constraints.max_distance_km),
        ("DURATION_LIMIT_EXCEEDED", "estimatedDurationH", options.constraints.max_duration_h),
        ("ELEVATION_LIMIT_EXCEEDED", "elevationGainM", options.constraints.max_elevation_gain_m),
    )
    for code, field, limit in limits:
        if limit is not None:
            value = route[field]
            check(
                code,
                value,
                limit,
                "UNKNOWN" if value is None else "PASS" if value <= limit else "FAIL",
            )
    for kind, excluded, field in (
        ("OBSTACLE", options.constraints.excluded_obstacles, "technicalObstacles"),
        ("TERRAIN", options.constraints.excluded_terrain, "terrainTypes"),
    ):
        values = route[field]
        for item in sorted(set(excluded)):
            state = "UNKNOWN" if values is None else "FAIL" if item in values else "PASS"
            if kind == "OBSTACLE" and item in route.get("confirmedObstacles", []):
                state = "FAIL"
            if (
                kind == "OBSTACLE"
                and item in route.get("candidateObstacles", [])
                and state != "FAIL"
            ):
                state = "UNKNOWN"
            check("EXCLUDED_" + kind + "_" + item, values, item, state)
    state = (
        "EXCLUDED"
        if any(c["status"] == "FAIL" for c in checks)
        else ("NEEDS_VERIFICATION" if any(c["status"] == "UNKNOWN" for c in checks) else "ELIGIBLE")
    )
    return state, checks


def skills(route: dict, profile: dict, options: MatchingOptions):
    required = set(route.get("terrainTypes") or []) | set(route.get("technicalObstacles") or [])
    required |= set(route.get("confirmedObstacles", [])) & set(SKILL_FIELDS)
    checks = []
    for item in sorted(required & set(SKILL_FIELDS)):
        evidence = profile.get("technicalSkills", {}).get(SKILL_FIELDS[item], {})
        state = (
            "CONFIRMED"
            if evidence.get("confirmed") == "YES"
            else "DECLARED"
            if evidence.get("declared") == "YES"
            else ("INSUFFICIENT" if evidence.get("declared") == "NO" else "NOT_CONFIRMED")
        )
        checks.append(
            {
                "skill": item,
                "status": state,
                "declared": evidence.get("declared", "UNKNOWN"),
                "confirmed": evidence.get("confirmed", "UNKNOWN"),
            }
        )
    terrain_experience = profile.get("hikingExperience", {}).get("terrainExperience", [])
    for item in sorted(required & {"FOREST", "MOUNTAIN"}):
        # A terrain declaration is experience, not independently verified special skill evidence.
        checks.append(
            {
                "skill": item,
                "status": "CONFIRMED" if item in terrain_experience else "NOT_CONFIRMED",
                "source": "QUESTIONNAIRE",
                "critical": False,
            }
        )
    if route["navigationDifficulty"] in ("UNMARKED", "DIFFICULT") or "UNMARKED_TRAIL" in required:
        checks.append(
            {
                "skill": "NAVIGATION",
                "status": "INSUFFICIENT"
                if options.navigation_experience == "NO"
                else "DECLARED"
                if options.navigation_experience == "YES"
                else "NOT_CONFIRMED",
                "declared": options.navigation_experience,
                "confirmed": "UNKNOWN",
            }
        )
    if (
        route["technicalObstacles"] is None
        or route["terrainTypes"] is None
        or route["navigationDifficulty"] == "UNKNOWN"
    ):
        checks.append({"skill": "ROUTE_REQUIREMENTS", "status": "NOT_CONFIRMED"})
    critical = [c for c in checks if c.get("critical", True)]
    status = (
        "INSUFFICIENT"
        if any(c["status"] == "INSUFFICIENT" for c in critical)
        else (
            "NOT_CONFIRMED"
            if any(c["status"] == "NOT_CONFIRMED" for c in critical)
            else "DECLARED"
            if any(c["status"] == "DECLARED" for c in checks)
            else "CONFIRMED"
            if critical
            else "NOT_REQUIRED"
        )
    )
    return status, checks


def history_evidence(route: dict, profile: dict, today: date, config: Rules):
    evidence = []
    ages = config.history_age_thresholds
    for item in profile.get("completionHistory", []):
        if item.get("deleted"):
            continue
        complete = item.get("completionStatus") == "COMPLETED"
        fatigue = item.get("completionReason") == "PHYSICAL_FATIGUE"
        if not complete and not fatigue:
            continue
        try:
            completed_at = date.fromisoformat(item["completedAt"])
            rpe = item["perceivedExertion"]
            if (
                completed_at > today
                or isinstance(rpe, bool)
                or not isinstance(rpe, int)
                or not 1 <= rpe <= 5
            ):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        actual = item.get("actualMetrics", {})
        deviations = []
        fields = []
        for name, (route_field, _, _) in DIMENSIONS.items():
            old_field = "durationH" if name == "duration" else route_field
            new, old = route[route_field], actual.get(old_field)
            if new is not None and old is not None and math.isfinite(old) and old >= 0:
                deviations.append((abs(new - old) / max(new, old, config.epsilon[name])) ** 2)
                fields.append(name)
        if not deviations:
            continue
        difference = math.sqrt(sum(deviations) / len(deviations))
        if difference > config.similarity_threshold:
            continue
        recency = "OUTDATED"
        for months, label in (
            (ages.recent_months, "RECENT"),
            (ages.current_months, "CURRENT"),
            (ages.historical_months, "HISTORICAL"),
        ):
            if completed_at >= subtract_months(today, months):
                recency = label
                break
        terrain = set(actual.get("terrainTypes", []))
        compatible = route["terrainTypes"] is not None and set(route["terrainTypes"]).issubset(
            terrain
        )
        critical_requirements = set(route["technicalObstacles"] or []) & set(SKILL_FIELDS)
        compatible = (
            compatible
            and critical_requirements.issubset(terrain)
            and route["technicalObstacles"] is not None
        )
        load = "PHYSICAL_DIFFICULTY" if not complete else "COMFORTABLE" if rpe <= 3 else "HIGH_LOAD"
        sufficient = len(fields) == 3 and compatible and recency in ("RECENT", "CURRENT")
        evidence.append(
            {
                "completionId": item["completionId"],
                "routeId": item["routeId"],
                "completedAt": item["completedAt"],
                "difference": difference,
                "dimensionsCompared": fields,
                "terrainCompatible": compatible,
                "recency": recency,
                "classification": load,
                "usableForConfirmation": sufficient and complete and rpe <= 3,
                "verified": actual.get("pathVerification") == "VERIFIED",
                "actualMetrics": actual,
                "dataSource": item.get("dataSource", "USER_FEEDBACK"),
            }
        )
    age_order = {"RECENT": 0, "CURRENT": 1, "HISTORICAL": 2, "OUTDATED": 3}
    evidence.sort(key=lambda e: (age_order[e["recency"]], e["difference"], e["completionId"]))
    # Keep adverse evidence visible even when the nearest-N positives fill the list.
    selected = evidence[: config.similar_routes_limit]
    for item in evidence:
        if item["classification"] != "COMFORTABLE" and item not in selected:
            selected.append(item)
    return selected


def evaluate(route: dict, profile: dict, options: MatchingOptions, today: date, config=rules):
    state, checks = eligibility(route, options, today, config)
    candidates = sorted(set(route.get("candidateObstacles", [])))
    if candidates and state != "EXCLUDED":
        state = "NEEDS_VERIFICATION"
    result = MatchResult(
        route_id=route["routeId"],
        route_name=route["name"],
        eligibility_status=state,
        match_status=state if state != "ELIGIBLE" else "INSUFFICIENT_DATA",
        constraint_checks=checks,
        route_data_version=route.get("dataVersion", {}),
        warnings=list(route.get("warnings", [])),
    )
    if state != "EXCLUDED":
        for obstacle in candidates:
            result.explanation_factors.append(
                factor("UNVERIFIED_ROUTE_OBSTACLE", obstacle, impact="UNCERTAINTY")
            )
    for check in checks:
        if check["status"] != "PASS":
            result.explanation_factors.append(
                factor(
                    check["code"],
                    check["routeValue"],
                    check["userReferenceValue"],
                    impact="NEGATIVE" if check["status"] == "FAIL" else "UNCERTAINTY",
                )
            )
    if state == "EXCLUDED":
        result.confidence_reasons = ["MANDATORY_CONSTRAINT_FAILED", "NO_PHYSICAL_EVALUATION"]
        return result
    physical = profile.get("physicalCapability", {})
    for name, (field, reference_field, _) in DIMENSIONS.items():
        result.dimensions[name] = dimension(
            route[field], physical.get(reference_field), name, config
        )
        dim = result.dimensions[name]
        dim.reference_provenance = {
            "source": dim.source,
            "verificationMethod": "SELF_DECLARED",
            "obtainedAt": None,
            "acquisitionDateKnown": False,
            "lastProfileUpdateAt": profile.get("profileMetadata", {}).get("updatedAt"),
            "valueMissing": dim.user_reference_value is None,
        }
        code = name.upper() + (
            "_UNKNOWN"
            if dim.status == "UNKNOWN"
            else "_WITHIN_CAPABILITY"
            if dim.status == "MATCH"
            else "_ABOVE_CAPABILITY"
        )
        result.explanation_factors.append(
            factor(
                code,
                dim.route_value,
                dim.user_reference_value,
                dim.unit,
                "UNCERTAINTY"
                if dim.status == "UNKNOWN"
                else "POSITIVE"
                if dim.status == "MATCH"
                else "NEGATIVE",
            )
        )
        if dim.uncertainty:
            result.warnings.append(name.upper() + "_INTERVAL_UNCERTAINTY")
    result.skills_status, result.skill_checks = skills(route, profile, options)
    if result.skills_status == "DECLARED":
        result.warnings.append("SKILLS_SELF_DECLARED")
    for check in result.skill_checks:
        if check["status"] in ("INSUFFICIENT", "NOT_CONFIRMED"):
            result.explanation_factors.append(
                factor(
                    "SKILL_" + check["status"],
                    check["skill"],
                    check.get("declared"),
                    impact="NEGATIVE" if check["status"] == "INSUFFICIENT" else "UNCERTAINTY",
                )
            )
    known = [d.status for d in result.dimensions.values() if d.status != "UNKNOWN"]
    unknown = len(known) != 3
    if unknown:
        result.warnings.append("PARTIAL_PHYSICAL_EVALUATION")
    if state == "ELIGIBLE":
        if result.skills_status == "INSUFFICIENT":
            result.match_status = "SIGNIFICANTLY_ABOVE"
        elif "SIGNIFICANTLY_ABOVE" in known:
            result.match_status = "SIGNIFICANTLY_ABOVE"
        elif result.skills_status == "NOT_CONFIRMED" or route["distanceKm"] is None or not known:
            result.match_status = "INSUFFICIENT_DATA"
        elif any(k != "MATCH" for k in known):
            result.match_status = "ABOVE_USUAL_LOAD"
        else:
            result.match_status = "INSUFFICIENT_DATA" if unknown else "MATCH"
    evidence = history_evidence(route, profile, today, config)
    result.historical_evidence = evidence
    result.similar_routes = list(dict.fromkeys(e["routeId"] for e in evidence))
    relevant = [
        e for e in evidence if e["terrainCompatible"] and e["recency"] in ("RECENT", "CURRENT")
    ]
    positives = [e for e in relevant if e["usableForConfirmation"]]
    adverse = [e for e in relevant if e["classification"] in ("HIGH_LOAD", "PHYSICAL_DIFFICULTY")]
    for item in relevant:
        result.explanation_factors.append(
            factor(
                "HISTORY_" + item["classification"],
                item["actualMetrics"],
                item["completionId"],
                impact="POSITIVE"
                if item["usableForConfirmation"]
                else "UNCERTAINTY"
                if item["classification"] == "COMFORTABLE"
                else "NEGATIVE",
            )
        )
    if adverse and result.match_status == "MATCH":
        result.match_status = "ABOVE_USUAL_LOAD"
    if positives and adverse:
        result.warnings.append("CONFLICTING_HISTORY")
    # v1 keeps declared interval matching conservative; history cannot relax safety checks.
    result.confidence_reasons = ["QUESTIONNAIRE_ONLY" if not evidence else "HISTORY_AVAILABLE"]
    complete_data = (
        not unknown
        and result.skills_status in ("CONFIRMED", "NOT_REQUIRED")
        and state == "ELIGIBLE"
    )
    if positives and not adverse and complete_data and not route.get("warnings"):
        result.confidence = "MEDIUM"
        result.confidence_reasons = ["COMPARABLE_RECENT_HISTORY", "SELF_REPORTED_EVIDENCE"]
        if (
            sum(e["verified"] and e["recency"] == "RECENT" for e in positives)
            >= config.high_confidence_min_confirmed
        ):
            result.confidence = "HIGH"
            result.confidence_reasons = ["MULTIPLE_RECENT_VERIFIED_OBSERVATIONS"]
    elif adverse:
        result.confidence_reasons.append("ADVERSE_OR_CONFLICTING_HISTORY")
    if unknown or any(d.uncertainty for d in result.dimensions.values()):
        result.confidence = "LOW"
        result.confidence_reasons.append("INCOMPLETE_OR_INTERVAL_UNCERTAIN_DATA")
    return result


def rank_results(results: list[MatchResult], routes: dict, options: MatchingOptions):
    confidence_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    status_order = {"MATCH": 0, "ABOVE_USUAL_LOAD": 1}
    selected = []
    for result in results:
        route = routes.get(result.route_id, {})
        score = int(route.get("routeType") in options.preferences.route_types)
        score += int(route.get("region") in options.preferences.regions)
        score += len(set(route.get("terrainTypes") or []) & set(options.preferences.terrain_types))
        result.ranking_factors = {
            "preferenceMatches": score,
            "categoryFirst": True,
            "stableTieBreak": result.route_id,
        }
        if result.eligibility_status == "ELIGIBLE" and result.match_status in status_order:
            selected.append(result)
    selected.sort(
        key=lambda r: (
            status_order[r.match_status],
            -r.ranking_factors["preferenceMatches"],
            confidence_order[r.confidence],
            r.route_id,
        )
    )
    for position, result in enumerate(selected, 1):
        result.rank = position
    remaining = sorted((r for r in results if r.rank is None), key=lambda r: r.route_id)
    return selected + remaining, [r.route_id for r in selected]
