from __future__ import annotations

import copy
import statistics
import time
from datetime import date
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_capability import QUESTIONNAIRE, completion

from v_pohod.api.capability import router as capability_router
from v_pohod.api.matching import router
from v_pohod.capability.schemas import Questionnaire
from v_pohod.capability.service import save_questionnaire
from v_pohod.db.session import get_db
from v_pohod.matching.config import Rules, rules
from v_pohod.matching.engine import dimension, evaluate, rank_results
from v_pohod.matching.schemas import MatchingOptions, RouteRequirements
from v_pohod.matching.service import normalized_route, save_requirements
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.ui.matching import router as ui_router

pytest_plugins = ("test_capability",)
TODAY = date(2026, 10, 11)


@pytest.fixture
def demand():
    return {
        "routeId": str(uuid4()),
        "name": "Route",
        "distanceKm": 12.0,
        "elevationGainM": 250.0,
        "estimatedDurationH": 4.0,
        "activity": "WALKING",
        "region": "LENINGRAD_OBLAST",
        "durationDays": 1,
        "routeStatus": "OPEN",
        "access": "PUBLIC",
        "reviewedAt": str(TODAY),
        "navigationDifficulty": "MARKED",
        "routeType": "LOOP",
        "terrainTypes": [],
        "technicalObstacles": [],
        "candidateObstacles": [],
        "warnings": [],
    }


@pytest.fixture
def capability():
    return {
        "physicalCapability": {
            "comfortableDistanceKm": {"min": 15, "max": 15, "source": "QUESTIONNAIRE"},
            "comfortableElevationM": {"min": 300, "max": 300, "source": "QUESTIONNAIRE"},
            "comfortableDurationH": {"min": 5, "max": 5, "source": "QUESTIONNAIRE"},
        },
        "technicalSkills": {},
        "hikingExperience": {"terrainExperience": []},
        "completionHistory": [],
    }


def observation(route, *, rpe=2, status="COMPLETED", reason=None, day="2026-10-01", **actual):
    return {
        "completionId": str(uuid4()),
        "routeId": str(uuid4()),
        "completedAt": day,
        "completionStatus": status,
        "perceivedExertion": rpe,
        "completionReason": reason,
        "actualMetrics": {
            "distanceKm": route["distanceKm"],
            "elevationGainM": route["elevationGainM"],
            "durationH": route["estimatedDurationH"],
            "terrainTypes": route["terrainTypes"],
            "pathVerification": "UNVERIFIED",
            **actual,
        },
        "dataSource": "USER_FEEDBACK",
    }


def match(route, profile, options=None):
    return evaluate(route, profile, options or MatchingOptions(), TODAY)


def test_match_and_no_history_low(demand, capability):
    result = match(demand, capability)
    assert result.match_status == "MATCH"
    assert result.eligibility_status == "ELIGIBLE"
    assert result.confidence == "LOW"
    assert result.skills_status == "NOT_REQUIRED"
    assert all(d.status == "MATCH" for d in result.dimensions.values())
    assert {f["code"] for f in result.explanation_factors} >= {
        "DISTANCE_WITHIN_CAPABILITY",
        "ELEVATION_WITHIN_CAPABILITY",
    }


@pytest.mark.parametrize(
    "value,status",
    [
        (10, "MATCH"),
        (10.01, "SLIGHTLY_ABOVE"),
        (12, "SLIGHTLY_ABOVE"),
        (12.01, "ABOVE"),
        (15, "ABOVE"),
        (15.01, "SIGNIFICANTLY_ABOVE"),
    ],
)
def test_threshold_boundaries(value, status):
    assert dimension(value, {"min": 10, "max": 10}, "distance", rules).status == status


def test_interval_conservative_zero_and_open_boundaries():
    result = dimension(12, {"min": 10, "max": 15}, "distance", rules)
    assert result.status == "SLIGHTLY_ABOVE"
    assert result.ratio_min == 0.8 and result.ratio_max == 1.2
    assert result.possible_categories == ["MATCH", "SLIGHTLY_ABOVE"]
    assert result.ratio is None and result.uncertainty
    zero = dimension(4, {"min": 0, "max": 5}, "distance", rules)
    assert zero.status == "UNKNOWN" and zero.ratio_min == 0.8 and zero.ratio_max is None
    assert dimension(12, {"min": 0, "max": 0}, "distance", rules).status == "UNKNOWN"
    opened = dimension(12, {"min": 20, "max": None}, "distance", rules)
    assert opened.status == "MATCH" and opened.ratio_max == 0.6 and opened.uncertainty
    assert dimension(None, {"min": 10, "max": 15}, "distance", rules).status == "UNKNOWN"
    overflow = dimension(100, {"min": 1e-308, "max": 1e-308}, "distance", rules)
    assert overflow.status == "SIGNIFICANTLY_ABOVE" and overflow.ratio_max is None


@pytest.mark.parametrize(
    "field,limit,value,code",
    [
        ("distanceKm", "maxDistanceKm", 11, "DISTANCE_LIMIT_EXCEEDED"),
        ("estimatedDurationH", "maxDurationH", 3, "DURATION_LIMIT_EXCEEDED"),
        ("elevationGainM", "maxElevationGainM", 200, "ELEVATION_LIMIT_EXCEEDED"),
    ],
)
def test_hard_limits_before_physical(demand, capability, field, limit, value, code):
    result = match(
        demand, capability, MatchingOptions.model_validate({"constraints": {limit: value}})
    )
    assert result.match_status == "EXCLUDED" and result.dimensions == {}
    assert code in [f["code"] for f in result.explanation_factors]
    demand[field] = None
    result = match(
        demand, capability, MatchingOptions.model_validate({"constraints": {limit: value}})
    )
    assert result.eligibility_status == "NEEDS_VERIFICATION"


def test_unknown_vs_absent_fords(demand, capability):
    options = MatchingOptions.model_validate({"constraints": {"excludedObstacles": ["FORD"]}})
    demand["technicalObstacles"] = None
    assert match(demand, capability, options).match_status == "NEEDS_VERIFICATION"
    demand["technicalObstacles"] = []
    assert match(demand, capability, options).match_status == "MATCH"
    demand["candidateObstacles"] = ["FORD"]
    assert match(demand, capability, options).match_status == "NEEDS_VERIFICATION"
    demand["technicalObstacles"] = ["FORD"]
    assert match(demand, capability, options).match_status == "EXCLUDED"
    demand["technicalObstacles"] = None
    demand["confirmedObstacles"] = ["FORD"]
    assert match(demand, capability, options).match_status == "EXCLUDED"


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("activity", "WATER", "EXCLUDED"),
        ("activity", "UNKNOWN", "NEEDS_VERIFICATION"),
        ("durationDays", 2, "EXCLUDED"),
        ("durationDays", None, "NEEDS_VERIFICATION"),
        ("region", "OTHER", "EXCLUDED"),
        ("routeStatus", "CLOSED", "EXCLUDED"),
        ("routeStatus", "SEASONAL", "NEEDS_VERIFICATION"),
        ("access", "PROHIBITED", "EXCLUDED"),
        ("access", "UNKNOWN", "NEEDS_VERIFICATION"),
        ("reviewedAt", None, "NEEDS_VERIFICATION"),
        ("reviewedAt", "2020-01-01", "NEEDS_VERIFICATION"),
    ],
)
def test_scope_access_and_freshness(demand, capability, field, value, status):
    demand[field] = value
    assert match(demand, capability).match_status == status


def test_no_averaging_unknowns_and_no_max_experience_fallback(demand, capability):
    demand["elevationGainM"] = 390
    assert match(demand, capability).match_status == "ABOVE_USUAL_LOAD"
    demand["elevationGainM"] = 500
    assert match(demand, capability).match_status == "SIGNIFICANTLY_ABOVE"
    demand["elevationGainM"] = None
    result = match(demand, capability)
    assert result.dimensions["elevation"].status == "UNKNOWN"
    assert result.match_status == "INSUFFICIENT_DATA"
    capability["physicalCapability"]["comfortableElevationM"] = None
    capability["hikingExperience"]["maxElevationM"] = {"min": 1000, "max": 1500}
    demand["elevationGainM"] = 200
    assert match(demand, capability).dimensions["elevation"].status == "UNKNOWN"


def test_critical_skills_and_navigation(demand, capability):
    demand["technicalObstacles"] = ["FORD"]
    capability["technicalSkills"]["fordCrossingExperience"] = {
        "declared": "YES",
        "confirmed": "UNKNOWN",
    }
    declared = match(demand, capability)
    assert declared.match_status == "MATCH"
    assert declared.skills_status == "DECLARED"
    assert declared.skill_checks[0]["confirmed"] == "UNKNOWN"
    assert declared.confidence == "LOW"
    capability["technicalSkills"]["fordCrossingExperience"]["declared"] = "NO"
    assert match(demand, capability).match_status == "SIGNIFICANTLY_ABOVE"
    capability["technicalSkills"]["fordCrossingExperience"]["confirmed"] = "YES"
    assert match(demand, capability).match_status == "MATCH"
    demand["technicalObstacles"] = []
    demand["navigationDifficulty"] = "UNMARKED"
    assert (
        match(demand, capability, MatchingOptions(navigation_experience="NO")).match_status
        == "SIGNIFICANTLY_ABOVE"
    )
    assert (
        match(demand, capability, MatchingOptions(navigation_experience="YES")).match_status
        == "MATCH"
    )


def test_candidate_obstacle_requires_route_review_not_user_skill(demand, capability):
    demand["candidateObstacles"] = ["FORD"]
    result = match(demand, capability)
    assert result.eligibility_status == "NEEDS_VERIFICATION"
    assert result.match_status == "NEEDS_VERIFICATION"
    assert result.skills_status == "NOT_REQUIRED"
    assert not result.skill_checks
    assert any(f["code"] == "UNVERIFIED_ROUTE_OBSTACLE" for f in result.explanation_factors)
    capability["technicalSkills"]["fordCrossingExperience"] = {"declared": "YES"}
    assert match(demand, capability).match_status == "NEEDS_VERIFICATION"


def test_marked_trail_declared_experience_is_not_independent_confirmation(demand, capability):
    demand["terrainTypes"] = ["MARKED_TRAIL"]
    assert match(demand, capability).match_status == "INSUFFICIENT_DATA"
    capability["technicalSkills"]["markedTrailsExperience"] = {
        "declared": "YES",
        "confirmed": "UNKNOWN",
    }
    capability["completionHistory"] = [observation(demand), observation(demand, rpe=3)]
    result = match(demand, capability)
    assert result.match_status == "MATCH"
    assert result.skills_status == "DECLARED"
    assert result.confidence == "LOW"
    assert "SKILLS_SELF_DECLARED" in result.warnings
    capability["technicalSkills"]["markedTrailsExperience"]["declared"] = "NO"
    assert match(demand, capability).match_status == "SIGNIFICANTLY_ABOVE"


def test_history_positive_heavy_weather_and_conflict(demand, capability):
    capability["completionHistory"] = [observation(demand), observation(demand, rpe=3)]
    result = match(demand, capability)
    assert len(result.similar_routes) == 2 and result.confidence == "MEDIUM"
    capability["completionHistory"].append(observation(demand, rpe=5))
    result = match(demand, capability)
    assert result.match_status == "ABOVE_USUAL_LOAD" and result.confidence == "LOW"
    assert "CONFLICTING_HISTORY" in result.warnings
    assert sum(e["usableForConfirmation"] for e in result.historical_evidence) == 2
    capability["completionHistory"] = [observation(demand, status="PARTIAL", reason="WEATHER")]
    assert match(demand, capability).match_status == "MATCH"
    assert match(demand, capability).historical_evidence == []
    capability["completionHistory"] = [
        observation(demand, status="PARTIAL", reason="PHYSICAL_FATIGUE")
    ]
    assert match(demand, capability).match_status == "ABOVE_USUAL_LOAD"


def test_history_age_partial_data_and_terrain(demand, capability):
    capability["completionHistory"] = [observation(demand, day="2020-01-01")]
    result = match(demand, capability)
    assert result.confidence == "LOW" and result.historical_evidence[0]["recency"] == "OUTDATED"
    capability["completionHistory"] = [observation(demand, elevationGainM=None)]
    result = match(demand, capability)
    assert len(result.historical_evidence[0]["dimensionsCompared"]) == 2
    assert not result.historical_evidence[0]["usableForConfirmation"]
    assert result.confidence == "LOW"
    demand["terrainTypes"] = ["FOREST"]
    capability["completionHistory"] = [observation(demand, terrainTypes=["MOUNTAIN"])]
    assert not match(demand, capability).historical_evidence[0]["terrainCompatible"]


def test_history_never_relaxes_safety_or_creates_comfortable_maxima(demand, capability):
    demand["elevationGainM"] = 600
    capability["completionHistory"] = [observation(demand)]
    assert match(demand, capability).match_status == "SIGNIFICANTLY_ABOVE"
    before = copy.deepcopy(capability)
    match(demand, capability)
    assert capability == before
    capability["completionHistory"] = [
        observation(demand, elevationGainM=300, distanceKm=30),
        observation(demand, elevationGainM=1200, distanceKm=6),
    ]
    assert match(demand, capability).match_status == "SIGNIFICANTLY_ABOVE"


def test_multiple_verified_high_confidence(demand, capability):
    capability["completionHistory"] = [
        observation(demand, pathVerification="VERIFIED") for _ in range(3)
    ]
    assert match(demand, capability).confidence == "HIGH"
    for item in capability["completionHistory"]:
        item["actualMetrics"]["pathVerification"] = "UNVERIFIED"
    assert match(demand, capability).confidence == "MEDIUM"


def test_stable_ranking_category_then_preferences(demand, capability):
    one, two, three = copy.deepcopy(demand), copy.deepcopy(demand), copy.deepcopy(demand)
    one["routeId"], two["routeId"], three["routeId"] = "a", "b", "c"
    three["distanceKm"] = 18
    three["terrainTypes"] = ["FOREST"]
    options = MatchingOptions.model_validate({"preferences": {"terrainTypes": ["FOREST"]}})
    results = [match(route, capability) for route in (three, two, one)]
    ranked, ids = rank_results(results, {r["routeId"]: r for r in (one, two, three)}, options)
    assert ids == ["a", "b", "c"]
    assert [r.rank for r in ranked] == [1, 2, 3]
    three["distanceKm"] = 50
    results = [match(route, capability) for route in (three, two, one)]
    ranked, ids = rank_results(results, {r["routeId"]: r for r in (one, two, three)}, options)
    assert ids == ["a", "b"] and ranked[-1].rank is None


def test_rules_validation_and_fingerprint():
    data = rules.model_dump(mode="json", by_alias=True)
    assert Rules.model_validate(data).fingerprint() == rules.fingerprint()
    changed = copy.deepcopy(data)
    changed["thresholds"]["elevation"]["above"] = 1.6
    assert Rules.model_validate(changed).fingerprint() != rules.fingerprint()
    data["thresholds"]["distance"]["above"] = 0.5
    with pytest.raises(ValidationError):
        Rules.model_validate(data)


@pytest.fixture
def matching_client(sessions):
    app = FastAPI()
    app.include_router(router)
    app.include_router(capability_router)
    app.include_router(ui_router)

    def dependency():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = dependency
    with TestClient(app) as client:
        yield client


def prepare(client, route_id):
    client.post(
        "/api/v1/users/local/capability-profile",
        json={**QUESTIONNAIRE, "comfortableElevationM": {"min": 100, "max": 100}},
    )
    data = RouteRequirements(
        activity="WALKING",
        region="LENINGRAD_OBLAST",
        duration_days=1,
        route_status="OPEN",
        access="PUBLIC",
        navigation_difficulty="MARKED",
        terrain_types=[],
        technical_obstacles=[],
        reviewed_at=date.today(),
        source_note="Test fixture",
    )
    response = client.put(
        f"/api/v1/routes/{route_id}/matching-requirements",
        json=data.model_dump(mode="json", by_alias=True),
    )
    assert response.status_code == 200


def test_matching_ui_explains_unranked_and_missing_elevation(matching_client, processed_id):
    client = matching_client
    client.post("/api/v1/users/local/capability-profile", json=QUESTIONNAIRE)
    response = client.get("/matching")
    assert response.status_code == 200
    assert 'id="matching-summary"' in response.text
    assert "Наиболее подходящий маршрут не определён" in response.text
    assert "Не участвует в рейтинге" in response.text
    assert "порядок карточек не означает" in response.text
    assert "/profile#comfortable-elevation" in response.text
    result = client.post("/api/v1/users/local/matches", json={"routeIds": [processed_id]}).json()[
        "results"
    ][0]
    assert result["rank"] is None
    assert result["eligibilityStatus"] == "NEEDS_VERIFICATION"
    assert result["dimensions"]["elevation"]["userReferenceValue"] is None


def test_api_determinism_saved_options_history_and_versions(
    matching_client, processed_id, sessions, monkeypatch
):
    client = matching_client
    prepare(client, processed_id)
    path = "/api/v1/users/local/matches"
    payload = {"routeIds": [processed_id]}
    first = client.post(path, json=payload)
    assert first.status_code == 200
    assert first.json() == client.post(path, json=payload).json()
    assert first.json()["results"][0]["matchStatus"] == "MATCH"
    before = client.get("/api/v1/users/local/capability-profile").json()
    client.put(
        "/api/v1/users/local/matching-options", json={"constraints": {"maxDistanceKm": 0.01}}
    )
    second = client.post(path, json=payload).json()
    assert second["results"][0]["matchStatus"] == "EXCLUDED"
    assert second["recommendedRouteIds"] == []
    assert second["optionsVersion"] == 1
    assert second["profileVersion"] == before["profileVersion"]
    assert second["optionsHash"] != first.json()["optionsHash"]
    override = client.post(path, json={**payload, "options": {}}).json()
    assert override["results"][0]["matchStatus"] == "MATCH"
    assert (
        client.get("/api/v1/users/local/matching-options").json()["options"]["constraints"][
            "maxDistanceKm"
        ]
        == 0.01
    )
    assert client.get("/api/v1/users/local/capability-profile").json() == before
    client.post("/api/v1/users/local/completions", json=completion(processed_id))
    assert client.post(path, json=payload).json()["profileVersion"] == before["profileVersion"] + 1
    assert client.get("/matching").status_code == 200
    assert client.get(f"/tracks/{processed_id}/requirements").status_code == 200
    assert client.get("/api/v1/matching/metrics").json()["requests"] >= 1
    from v_pohod.capability.service import bump, commit, require_profile
    from v_pohod.matching import service as matching_service

    original_evaluate = matching_service.evaluate

    def change_profile_during_evaluation(*args, **kwargs):
        result = original_evaluate(*args, **kwargs)
        with sessions() as db:
            bump(require_profile(db, "local"))
            commit(db)
        return result

    monkeypatch.setattr(matching_service, "evaluate", change_profile_during_evaluation)
    assert client.post(path, json=payload).status_code == 409


def test_default_unknown_metadata_and_route_errors_are_isolated(
    matching_client, processed_id, sessions
):
    client = matching_client
    client.post("/api/v1/users/local/capability-profile", json=QUESTIONNAIRE)
    missing = str(uuid4())
    result = client.post(
        "/api/v1/users/local/matches", json={"routeIds": [processed_id, missing]}
    ).json()
    assert len(result["results"]) == 2
    known = next(r for r in result["results"] if r["routeId"] == processed_id)
    assert known["matchStatus"] == "NEEDS_VERIFICATION"
    unknown = next(r for r in result["results"] if r["routeId"] == missing)
    assert unknown["warnings"] == ["ROUTE_NOT_FOUND"]
    with sessions() as db:
        route = db.get(ProcessedRoute, processed_id)
        original_geometry = copy.deepcopy(route.original_geometry)
        route.profile = {**route.profile, "metrics": {"distance2dM": -1}}
        db.commit()
    result = client.post(
        "/api/v1/users/local/matches", json={"routeIds": [processed_id, missing]}
    ).json()
    assert next(r for r in result["results"] if r["routeId"] == processed_id)["warnings"] == [
        "INVALID_ROUTE_DATA"
    ]
    with sessions() as db:
        assert db.get(ProcessedRoute, processed_id).original_geometry == original_geometry


def test_validation(matching_client, processed_id):
    client = matching_client
    assert (
        client.post("/api/v1/users/local/matches", json={"routeIds": [processed_id]}).status_code
        == 404
    )
    prepare(client, processed_id)
    for payload in [
        {"routeIds": []},
        {"routeIds": [processed_id] * 101},
        {"routeIds": ["invalid"]},
        {"routeIds": [processed_id], "options": {"constraints": {"maxDistanceKm": -1}}},
    ]:
        assert client.post("/api/v1/users/local/matches", json=payload).status_code == 422
    assert (
        client.put(
            f"/api/v1/routes/{processed_id}/matching-requirements",
            json={"reviewedAt": "2099-01-01"},
        ).status_code
        == 422
    )


def test_osm_candidate_not_absence_and_nearby_not_requirement(sessions, processed_id, monkeypatch):
    monkeypatch.setattr(rules, "osm_obstacles_enabled", True)
    from types import SimpleNamespace

    with sessions() as db:
        save_questionnaire(db, "local", Questionnaire.model_validate(QUESTIONNAIRE), True)
        save_requirements(db, processed_id, RouteRequirements(technical_obstacles=[]))
        route = db.get(ProcessedRoute, processed_id)
        from v_pohod.models.matching import MatchingRouteRequirements

        metadata = db.get(MatchingRouteRequirements, processed_id)
        candidate = {
            "id": "ford1",
            "type": "UNKNOWN_WATER_CROSSING",
            "verificationStatus": "REVIEW_REQUIRED",
        }
        osm = SimpleNamespace(
            obstacles=[candidate], occurrences=[{"obstacleId": "ford1"}], version=1
        )
        result = normalized_route(route, metadata, osm)
        assert result["candidateObstacles"] == ["FORD"]
        assert result["technicalObstacles"] == []
        osm.occurrences = []
        assert normalized_route(route, metadata, osm)["candidateObstacles"] == []
        osm.occurrences = [{"obstacleId": "ford1"}]
        candidate["type"] = "FORD"
        candidate["verificationStatus"] = "VERIFIED"
        metadata.data = RouteRequirements().model_dump(mode="json", by_alias=True)
        assert normalized_route(route, metadata, osm)["confirmedObstacles"] == ["FORD"]


def test_obstacle_review_lifecycle_api(matching_client, sessions, processed_id, monkeypatch):
    monkeypatch.setattr(rules, "osm_obstacles_enabled", True)
    from datetime import datetime, timedelta, timezone

    from v_pohod.models.osm import EnrichmentRun, EnrichmentState

    client = matching_client
    prepare(client, processed_id)
    run_id = str(uuid4())
    with sessions() as db:
        run = EnrichmentRun(
            id=run_id,
            route_id=processed_id,
            version=1,
            token=str(uuid4()),
            status="REVIEW_REQUIRED",
            step="COMPLETE",
            started_at=datetime.now(timezone.utc),
            config={},
            obstacles=[
                {
                    "id": "ford1",
                    "type": "UNKNOWN_WATER_CROSSING",
                    "verificationStatus": "REVIEW_REQUIRED",
                }
            ],
            occurrences=[{"obstacleId": "ford1"}],
        )
        db.add(run)
        db.add(
            EnrichmentState(
                route_id=processed_id, version=1, published_run_id=run_id, status="REVIEW_REQUIRED"
            )
        )
        db.commit()
    endpoint = f"/api/v1/routes/{processed_id}/matching-requirements"
    review_endpoint = f"/api/v1/routes/{processed_id}/obstacle-reviews"
    matches_endpoint = "/api/v1/users/local/matches"

    def result():
        return client.post(matches_endpoint, json={"routeIds": [processed_id]}).json()["results"][0]

    assert result()["matchStatus"] == "NEEDS_VERIFICATION"
    item = client.get(endpoint).json()["osmObstacles"][0]
    payload = {
        "obstacleId": "ford1",
        "osmVersion": 1,
        "fingerprint": item["fingerprint"],
        "decision": "REJECTED",
        "reviewedAt": date.today().isoformat(),
        "sourceNote": "Проверка на местности: на тропе мост, брода нет",
    }
    assert client.post(review_endpoint, json={**payload, "sourceNote": "   "}).status_code == 422
    assert client.post(review_endpoint, json={**payload, "osmVersion": 2}).status_code == 409
    assert client.post(review_endpoint, json=payload).status_code == 200
    assert result()["matchStatus"] == "MATCH"
    assert result()["routeDataVersion"]["obstacleReviewIds"]
    assert (
        client.post(
            review_endpoint,
            json={**payload, "reviewedAt": (date.today() - timedelta(days=366)).isoformat()},
        ).status_code
        == 200
    )
    assert result()["matchStatus"] == "NEEDS_VERIFICATION"
    assert client.post(review_endpoint, json=payload).status_code == 200
    assert (
        client.post(review_endpoint, json={**payload, "decision": "CONFIRMED"}).status_code == 200
    )
    assert result()["matchStatus"] == "INSUFFICIENT_DATA"
    client.put(
        "/api/v1/users/local/matching-options",
        json={"constraints": {"excludedObstacles": ["FORD"]}},
    )
    assert result()["matchStatus"] == "EXCLUDED"
    client.put("/api/v1/users/local/matching-options", json={})
    assert (
        client.post(review_endpoint, json={**payload, "decision": "UNRESOLVED"}).status_code == 200
    )
    assert result()["matchStatus"] == "NEEDS_VERIFICATION"
    assert client.post(review_endpoint, json=payload).status_code == 200
    history = client.get(endpoint).json()["osmObstacles"][0]["history"]
    assert len(history) == 6
    page = client.get(f"/tracks/{processed_id}/requirements")
    assert "Проверка препятствий OSM" in page.text
    assert 'class="obstacle-review-form"' in page.text
    with sessions() as db:
        run = db.get(EnrichmentRun, run_id)
        assert run.obstacles[0]["verificationStatus"] == "REVIEW_REQUIRED"
        run.version = 2
        db.commit()
    assert result()["matchStatus"] == "NEEDS_VERIFICATION"
    assert client.get(endpoint).json()["osmObstacles"][0]["review"] is None
    assert len(client.get(endpoint).json()["osmObstacles"][0]["history"]) == 6
    assert client.post(review_endpoint, json=payload).status_code == 409
    monkeypatch.setattr(rules, "osm_obstacles_enabled", False)
    assert result()["matchStatus"] == "MATCH"
    assert result()["routeDataVersion"]["obstacleReviewIds"] == []
    assert result()["routeDataVersion"]["osmObstaclesEnabled"] is False
    assert client.get(endpoint).json()["osmObstacles"] == []
    assert client.post(review_endpoint, json=payload).status_code == 410
    page = client.get(f"/tracks/{processed_id}/requirements").text
    assert "Проверка препятствий OSM" not in page
    assert "<legend>Препятствия</legend>" not in page
    assert 'name="obstaclesKnown"' not in page
    assert "<legend>Исключить препятствия</legend>" not in client.get("/matching").text
    with sessions() as db:
        from sqlalchemy import select

        from v_pohod.models.matching import ObstacleReview

        assert len(db.scalars(select(ObstacleReview)).all()) == 6


def test_batch_100_core_performance_and_determinism(demand, capability):
    options = MatchingOptions()
    capability["completionHistory"] = [observation(demand) for _ in range(10)]
    routes = [{**demand, "routeId": str(uuid4())} for _ in range(100)]
    timings = []
    baseline = None
    for _ in range(20):
        started = time.perf_counter()
        results = [evaluate(r, capability, options, TODAY) for r in routes]
        ranked, _ = rank_results(results, {r["routeId"]: r for r in routes}, options)
        output = [r.model_dump(mode="json", by_alias=True) for r in ranked]
        timings.append(time.perf_counter() - started)
        if baseline is None:
            baseline = output
        assert output == baseline
    p95 = statistics.quantiles(timings, n=20)[18]
    print(f"Matching 100 routes, 10 history entries: p95={p95 * 1000:.2f} ms")
    assert p95 < 0.5
