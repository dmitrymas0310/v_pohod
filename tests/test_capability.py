from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from conftest import FlatProvider
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from v_pohod.api.capability import router
from v_pohod.capability import service
from v_pohod.capability.schemas import Questionnaire
from v_pohod.db.session import get_db
from v_pohod.models.processed_route import ProcessedRoute
from v_pohod.processing.service import process_route
from v_pohod.repositories.processed_routes import create_processed_route
from v_pohod.ui.capability import router as ui_router

PREFIX = "/api/v1/users/test"
QUESTIONNAIRE = {
    "comfortableDistance": "10_15",
    "comfortableDuration": "4_6",
    "activityFrequency": "2_3_PER_WEEK",
    "perceivedExertion": "MODERATE",
    "hikesLastYear": "3_5",
    "maxElevation": "UNKNOWN",
    "consecutiveDays": "3_4",
    "backpackExperience": "UNKNOWN",
}


@pytest.fixture
def capability_client(sessions):
    app = FastAPI()
    app.include_router(router)
    app.include_router(ui_router)

    def dependency():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = dependency
    with TestClient(app) as client:
        yield client


@pytest.fixture
def processed_id(sessions, config, kml_bytes):
    with sessions() as db:
        route = create_processed_route(db, kml_bytes, "Test route", "", "", config)
        route_id, token = route.id, route.run_token
    process_route(route_id, token, sessions, FlatProvider())
    return route_id


def completion(route_id, **changes):
    return {
        "eventId": str(uuid4()),
        "routeId": route_id,
        "completedAt": str(date.today()),
        "completionStatus": "COMPLETED",
        "perceivedExertion": 2,
        "nextLoadPreference": "SAME",
        "actualMetrics": {
            "distanceKm": 17,
            "elevationGainM": 600,
            "durationH": 5.5,
            "terrainTypes": ["ROCKY"],
        },
        **changes,
    }


def create(client):
    response = client.post(PREFIX + "/capability-profile", json=QUESTIONNAIRE)
    assert response.status_code == 201
    return response.json()


def profile(client):
    response = client.get(PREFIX + "/capability-profile")
    assert response.status_code == 200
    return response.json()


def test_initial_ranges_unknowns_and_sources(capability_client):
    client = capability_client
    result = create(client)
    assert result["profileStatus"] == "INITIAL"
    assert result["profileVersion"] == 1
    assert result["dataCompleteness"] == "LOW"
    assert result["physicalCapability"]["comfortableDistanceKm"] == {
        "min": 10,
        "max": 15,
        "source": "QUESTIONNAIRE",
    }
    assert result["hikingExperience"]["maxElevationM"] is None
    assert result["hikingExperience"]["maxConsecutiveDays"] is None
    assert result["hikingExperience"]["consecutiveDaysRange"]["max"] == 4
    assert result["hikingExperience"]["backpackExperienceKg"] is None
    assert result["technicalSkills"]["fordCrossingExperience"]["confirmed"] == "UNKNOWN"
    assert result["completionHistory"] == []
    assert client.post(PREFIX + "/capability-profile", json=QUESTIONNAIRE).status_code == 409
    updated = {**QUESTIONNAIRE, "comfortableDistance": "OVER_20", "hikesLastYear": "UNKNOWN"}
    result = client.put(PREFIX + "/questionnaire", json=updated).json()
    assert result["physicalCapability"]["comfortableDistanceKm"]["max"] is None
    assert result["hikingExperience"]["hikesLastYear"] is None
    assert result["profileStatus"] == "UPDATED"
    assert result["profileVersion"] == 2


@pytest.mark.parametrize(
    "status,rpe,reason,classification,group",
    [
        ("COMPLETED", 1, None, "COMFORTABLE", "comfortableObservations"),
        ("COMPLETED", 2, None, "COMFORTABLE", "comfortableObservations"),
        ("COMPLETED", 3, None, "MODERATE", "comfortableObservations"),
        ("COMPLETED", 4, None, "HIGH_LOAD", "highLoadObservations"),
        ("COMPLETED", 5, None, "HIGH_LOAD", "highLoadObservations"),
        ("PARTIAL", 5, "PHYSICAL_FATIGUE", "PHYSICAL_DIFFICULTY", "negativeObservations"),
        ("NOT_COMPLETED", 3, "WEATHER", "INCONCLUSIVE", None),
        ("PARTIAL", 2, "UNKNOWN", "INCONCLUSIVE", None),
    ],
)
def test_classification(
    capability_client, processed_id, status, rpe, reason, classification, group
):
    client = capability_client
    create(client)
    data = completion(
        processed_id, completionStatus=status, perceivedExertion=rpe, completionReason=reason
    )
    response = client.post(PREFIX + "/completions", json=data)
    assert response.status_code == 201
    assert response.json()["loadClassification"] == classification
    result = profile(client)
    assert result["profileStatus"] == "OBSERVED"
    assert result["dataCompleteness"] == "MEDIUM"
    assert len(result["completionHistory"]) == 1
    assert sum(len(v) for v in result["observedCapability"].values()) == (1 if group else 0)
    if group:
        observation = result["observedCapability"][group][0]
        assert (
            observation["distanceKm"],
            observation["elevationGainM"],
            observation["durationH"],
        ) == (17, 600, 5.5)
    assert result["physicalCapability"]["comfortableDistanceKm"]["max"] == 15
    assert result["technicalSkills"]["rockyTerrainExperience"]["confirmed"] == "UNKNOWN"


def test_idempotency_edits_deletion_and_questionnaire_preserve_history(
    capability_client, processed_id
):
    client = capability_client
    create(client)
    data = completion(processed_id)
    first = client.post(PREFIX + "/completions", json=data).json()
    version = profile(client)["profileVersion"]
    repeated = client.post(PREFIX + "/completions", json=data)
    assert repeated.status_code == 200
    assert repeated.json()["completionId"] == first["completionId"]
    assert profile(client)["profileVersion"] == version
    assert (
        client.post(PREFIX + "/completions", json={**data, "perceivedExertion": 5}).status_code
        == 409
    )
    url = PREFIX + "/completions/" + first["completionId"]
    assert client.put(url, json={**data, "perceivedExertion": 5}).status_code == 200
    result = profile(client)
    assert result["observedCapability"]["comfortableObservations"] == []
    assert len(result["observedCapability"]["highLoadObservations"]) == 1
    assert result["profileStatus"] == "UPDATED"
    result = client.put(PREFIX + "/questionnaire", json=QUESTIONNAIRE).json()
    assert len(result["completionHistory"]) == 1
    assert client.delete(url).status_code == 204
    assert profile(client)["completionHistory"] == []
    assert profile(client)["dataCompleteness"] == "LOW"
    assert client.post(PREFIX + "/completions", json=data).json()["deleted"] is True
    assert profile(client)["completionHistory"] == []


def test_planned_and_actual_stay_separate(capability_client, processed_id, sessions):
    client = capability_client
    create(client)
    data = completion(
        processed_id,
        actualMetrics={},
        completionStatus="PARTIAL",
        completionReason="PHYSICAL_FATIGUE",
    )
    item = client.post(PREFIX + "/completions", json=data).json()
    assert item["plannedMetrics"]["distanceKm"] > 0
    assert item["actualMetrics"]["distanceKm"] is None
    assert item["actualMetrics"]["durationH"] is None
    with sessions() as db:
        route = db.get(ProcessedRoute, processed_id)
        route.profile = {**route.profile, "metrics": {"distance2dM": 999999}}
        db.commit()
    edited = client.put(
        PREFIX + "/completions/" + item["completionId"], json={**data, "perceivedExertion": 4}
    ).json()
    assert edited["plannedMetrics"] == item["plannedMetrics"]


def test_actual_track_is_not_verified_and_duration_not_estimated(capability_client, processed_id):
    client = capability_client
    create(client)
    item = client.post(
        PREFIX + "/completions",
        json=completion(processed_id, actualTrackId=processed_id, actualMetrics={}),
    ).json()
    assert item["actualMetrics"]["distanceKm"] == item["plannedMetrics"]["distanceKm"]
    assert item["actualMetrics"]["durationH"] is None
    assert item["actualMetrics"]["pathVerification"] == "UNVERIFIED"
    assert item["actualMetrics"]["fieldSources"]["distanceKm"] == "USER_SUPPLIED_TRACK"
    assert profile(client)["technicalSkills"]["rockyTerrainExperience"]["confirmed"] == "UNKNOWN"


def test_old_observations_retained_but_not_high_completeness(capability_client, processed_id):
    client = capability_client
    create(client)
    for _ in range(3):
        client.post(
            PREFIX + "/completions", json=completion(processed_id, completedAt="2020-01-01")
        )
    result = profile(client)
    assert result["dataCompleteness"] == "MEDIUM"
    assert len(result["observedCapability"]["comfortableObservations"]) == 3
    assert all(item["recency"] == "OUTDATED" for item in result["completionHistory"])


def test_track_snapshot_preserved_on_feedback_only_edit(capability_client, processed_id, sessions):
    client = capability_client
    create(client)
    data = completion(processed_id, actualTrackId=processed_id, actualMetrics={})
    item = client.post(PREFIX + "/completions", json=data).json()
    assert item["reportedMetrics"]["distanceKm"] is None
    with sessions() as db:
        route = db.get(ProcessedRoute, processed_id)
        route.profile = {**route.profile, "metrics": {"distance2dM": 999999}}
        db.commit()
    updated = client.put(
        PREFIX + "/completions/" + item["completionId"], json={**data, "perceivedExertion": 5}
    ).json()
    assert updated["actualMetrics"] == item["actualMetrics"]


def test_completeness_and_recalculate(capability_client, processed_id, monkeypatch):
    client = capability_client
    create(client)
    monkeypatch.setattr(service.settings, "high_completeness_min_observations", 3)
    for _ in range(2):
        client.post(PREFIX + "/completions", json=completion(processed_id))
    assert profile(client)["dataCompleteness"] == "MEDIUM"
    client.post(PREFIX + "/completions", json=completion(processed_id, actualMetrics={}))
    assert profile(client)["dataCompleteness"] == "MEDIUM"
    client.post(PREFIX + "/completions", json=completion(processed_id))
    result = profile(client)
    assert result["dataCompleteness"] == "HIGH"
    version = result["profileVersion"]
    refreshed = client.post(PREFIX + "/capability-profile/recalculate").json()
    assert refreshed["profileVersion"] == version + 1


@pytest.mark.parametrize(
    "value,expected",
    [
        (date(2026, 7, 11), "RECENT"),
        (date(2026, 7, 10), "CURRENT"),
        (date(2025, 10, 11), "CURRENT"),
        (date(2025, 10, 10), "HISTORICAL"),
        (date(2024, 10, 11), "HISTORICAL"),
        (date(2024, 10, 10), "OUTDATED"),
    ],
)
def test_recency_boundaries(value, expected):
    assert service.recency(value, date(2026, 10, 11)) == expected
    assert service.subtract_months(date(2024, 5, 31), 3) == date(2024, 2, 29)


def test_validation_and_isolation(capability_client, processed_id):
    client = capability_client
    assert client.get(PREFIX + "/capability-profile").status_code == 404
    create(client)
    assert (
        client.put(
            PREFIX + "/questionnaire",
            json={**QUESTIONNAIRE, "comfortableElevationM": {"min": 100, "max": 50}},
        ).status_code
        == 422
    )
    for updates in [
        {"perceivedExertion": 0},
        {"perceivedExertion": 6},
        {"perceivedExertion": True},
        {"completedAt": "2099-01-01"},
        {"actualMetrics": {"distanceKm": -1}},
        {"completionStatus": "PARTIAL"},
        {"completionReason": "WEATHER"},
        {"nextLoadPreference": "UNSUPPORTED"},
        {"actualMetrics": {"durationH": 0}},
    ]:
        assert (
            client.post(
                PREFIX + "/completions", json=completion(processed_id, **updates)
            ).status_code
            == 422
        )
    assert client.post(PREFIX + "/completions", json=completion(str(uuid4()))).status_code == 404
    item = client.post(PREFIX + "/completions", json=completion(processed_id)).json()
    client.post("/api/v1/users/other/capability-profile", json=QUESTIONNAIRE)
    assert (
        client.delete("/api/v1/users/other/completions/" + item["completionId"]).status_code == 404
    )


def test_optimistic_version_fences_stale_updates(sessions):
    with sessions() as db:
        service.save_questionnaire(db, "race", Questionnaire.model_validate(QUESTIONNAIRE), True)
    with sessions() as first, sessions() as second:
        a = service.require_profile(first, "race")
        b = service.require_profile(second, "race")
        service.bump(a)
        service.commit(first)
        service.bump(b)
        with pytest.raises(HTTPException) as error:
            service.commit(second)
        assert error.value.status_code == 409


def test_ui_empty_and_populated(capability_client, processed_id):
    client = capability_client
    assert client.get("/profile").status_code == 200
    client.post("/api/v1/users/local/capability-profile", json=QUESTIONNAIRE)
    client.post("/api/v1/users/local/completions", json=completion(processed_id))
    page = client.get("/profile")
    assert page.status_code == 200
    assert "Комфортные наблюдения" in page.text
    assert "data-edit=" in page.text and "data-delete=" in page.text
    assert "actualTrackId" in page.text
    assert 'id="comfortable-elevation"' in page.text
    assert "<details><summary>Привычный набор высоты" not in page.text
    assert "Привычный набор высоты</span><strong>Не указано" in page.text
    response = client.put(
        "/api/v1/users/local/questionnaire",
        json={**QUESTIONNAIRE, "comfortableElevationM": {"min": 100, "max": 300}},
    )
    assert response.status_code == 200
    assert "100.0 м - 300.0 м" in client.get("/profile").text
