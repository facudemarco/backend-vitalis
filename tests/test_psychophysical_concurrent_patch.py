"""Psychophysical records merge independent edits and refuse conflicting stale edits."""
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth.authentication import get_current_user
from routers import medical_record_psychotechnical as records


@pytest.fixture
def api(monkeypatch):
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE medical_record_psychotechnical (
                id TEXT PRIMARY KEY, patient_id TEXT, record_data TEXT,
                status TEXT, created_by_user_id TEXT, updated_by_user_id TEXT,
                created_at TEXT, updated_at TEXT
            )
        """))
        connection.execute(text("""
            INSERT INTO medical_record_psychotechnical (id,patient_id,record_data,status,created_by_user_id)
            VALUES ('rec','patient',:data,'draft','first')
        """), {"data": json.dumps({"first_names": "Ana", "legacy_key": "keep", "final_weight": "70"})})
    monkeypatch.setattr(records, "getConnectionForLogin", sessionmaker(bind=engine))
    current_user = SimpleNamespace(id="first", role="professional", is_active=True)
    app = FastAPI()
    app.include_router(records.router)
    app.dependency_overrides[get_current_user] = lambda: current_user
    with TestClient(app) as client:
        yield client, current_user
    engine.dispose()


URL = "/medical-records-psychophysical/rec"


def patch(client, changes, original, **kwargs):
    return client.patch(URL, json={"changes": changes, "original_values": original, **kwargs})


def test_independent_stale_snapshots_merge_and_keep_legacy_values(api):
    client, user = api
    first = patch(client, {"final_weight": "71"}, {"final_weight": "70"})
    assert first.status_code == 200
    user.id = "second"
    second = patch(client, {"final_ophthalmology": "Apto"}, {"final_ophthalmology": None})
    assert second.status_code == 200
    assert second.json()["record_data"] == {
        "first_names": "Ana", "legacy_key": "keep", "final_weight": "71", "final_ophthalmology": "Apto",
    }
    assert second.json()["updated_by_user_id"] == "second"


def test_same_field_conflict_is_atomic_and_idempotent_retry_allowed(api):
    client, _ = api
    assert patch(client, {"final_weight": "72"}, {"final_weight": "70"}).status_code == 200
    response = patch(client, {"final_weight": "73", "ecg_report": "new"}, {"final_weight": "70", "ecg_report": None})
    assert response.status_code == 409
    assert response.json()["detail"]["fields"] == ["final_weight"]
    retry = patch(client, {"final_weight": "72"}, {"final_weight": "70"})
    assert retry.status_code == 200
    assert "ecg_report" not in retry.json()["record_data"]


def test_ordinary_save_does_not_downgrade_completed_record(api):
    client, _ = api
    assert patch(client, {}, {}, status="completed", original_status="draft").status_code == 200
    response = patch(client, {"final_weight": "71"}, {"final_weight": "70"})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


def test_patch_disallows_unauthorized_roles_and_missing_preconditions(api):
    client, user = api
    assert patch(client, {"final_weight": "71"}, {}).status_code == 422
    assert patch(client, {}, {}, status="completed").status_code == 422
    user.role = "company"
    assert patch(client, {"final_weight": "71"}, {"final_weight": "70"}).status_code == 403
