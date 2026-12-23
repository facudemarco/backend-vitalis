"""End-to-end router tests with a local, isolated SQL database."""

from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from auth.authentication import get_current_user
from routers import companies, notifications, support


@pytest.fixture
def api(monkeypatch):
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def configure(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")
        dbapi_connection.create_function("UUID", 0, lambda: str(uuid.uuid4()))
        dbapi_connection.create_function(
            "UTC_TIMESTAMP", 0, lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        )

    with engine.begin() as conn:
        for statement in (
            """CREATE TABLE users (id TEXT PRIMARY KEY, first_name TEXT, last_name TEXT,
               dni TEXT, date_of_birth TEXT, phone TEXT, role TEXT, is_active INTEGER)""",
            "CREATE TABLE companies (id TEXT PRIMARY KEY, owner_user_id TEXT, name TEXT)",
            """CREATE TABLE patients (id TEXT PRIMARY KEY, first_name TEXT, last_name TEXT,
               dni INTEGER, date_of_birth TEXT, phone TEXT, address TEXT, social_security TEXT,
               company_id TEXT, user_id TEXT, study_type TEXT)""",
            """CREATE TABLE employee_notifications (
                id TEXT PRIMARY KEY, recipient_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                company_id TEXT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL, read_at TEXT,
                UNIQUE (recipient_user_id, patient_id))""",
            """CREATE TABLE support_tickets (id TEXT PRIMARY KEY, subject TEXT, body TEXT, status TEXT,
               user_id TEXT, user_role TEXT, response TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
               updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""",
        ):
            conn.execute(text(statement))
        conn.execute(text("""
            INSERT INTO users (id, role, is_active) VALUES
                ('owner', 'company', 1), ('other-owner', 'company', 1),
                ('sec-a', 'secretary', 1), ('sec-b', 'secretary', 1),
                ('sec-inactive', 'secretary', 0), ('admin', 'admin', 1),
                ('patient', 'patient', 1), ('professional', 'professional', 1)
        """))
        conn.execute(text("""
            INSERT INTO companies (id, owner_user_id, name) VALUES
                ('company-a', 'owner', 'Empresa Ejemplo SA'),
                ('company-b', 'other-owner', 'Otra Empresa')
        """))

    session = sessionmaker(bind=engine)
    for module in (companies, notifications, support):
        monkeypatch.setattr(module, "getConnectionForLogin", session)

    current = {"id": "owner", "role": "company", "is_active": True}
    app = FastAPI()
    for module in (companies, notifications, support):
        app.include_router(module.router)

    def current_user():
        return SimpleNamespace(**current)

    # Keep the real active-user and role checks; only replace token/profile retrieval.
    app.dependency_overrides[get_current_user] = current_user

    with TestClient(app) as client:
        yield client, current, engine
    engine.dispose()


def login(current, user_id, role):
    current.update(id=user_id, role=role)


def create_employee(client, company_id="company-a"):
    return client.post(f"/companies/{company_id}/employees", data={
        "first_name": "Ana", "last_name": "Pérez", "dni": "12345678",
        "date_of_birth": "1990-01-01", "phone": "123456789",
    })


def test_company_creation_notifies_each_active_secretary_independently(api):
    client, current, engine = api
    result = create_employee(client)
    assert result.status_code == 200
    patient_id = result.json()["patient_id"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT recipient_user_id FROM employee_notifications ORDER BY recipient_user_id")).scalars().all() == ["sec-a", "sec-b"]

    login(current, "sec-a", "secretary")
    inbox_response = client.get("/notifications")
    assert inbox_response.headers["Cache-Control"] == "no-store"
    inbox = inbox_response.json()
    assert inbox["unread_count"] == 1
    notice = inbox["notifications"][0]
    assert notice["employee_name"] == "Ana Pérez"
    assert notice["company_name"] == "Empresa Ejemplo SA"
    assert notice["patient_id"] == patient_id
    assert not notice["read"]

    login(current, "sec-b", "secretary")
    assert client.patch(f"/notifications/{notice['id']}/read").status_code == 404
    assert client.get("/notifications").json()["unread_count"] == 1
    login(current, "sec-a", "secretary")
    for _ in range(2):
        assert client.patch(f"/notifications/{notice['id']}/read").status_code == 200
    assert client.get("/notifications").json()["unread_count"] == 0
    assert client.get("/notifications").json()["notifications"][0]["read"] is True
    login(current, "sec-b", "secretary")
    assert client.get("/notifications").json()["unread_count"] == 1
    assert client.patch("/notifications/read-all").status_code == 200
    assert client.get("/notifications").json()["unread_count"] == 0

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM patients WHERE id = :id"), {"id": patient_id})
    assert client.get("/notifications").json()["notifications"] == []


@pytest.mark.parametrize("role", ["admin", "company", "professional", "patient"])
def test_notifications_require_secretary_role(api, role):
    client, current, _ = api
    login(current, "owner", role)
    assert client.get("/notifications").status_code == 403
    assert client.patch("/notifications/read-all").status_code == 403
    assert client.patch("/notifications/some-id/read").status_code == 403


def test_inactive_secretary_cannot_access_notifications(api):
    client, current, _ = api
    login(current, "sec-inactive", "secretary")
    current["is_active"] = False
    assert client.get("/notifications").status_code == 403
    assert client.patch("/notifications/read-all").status_code == 403


def test_other_company_and_staff_creation_do_not_notify(api):
    client, current, engine = api
    assert create_employee(client, "company-b").status_code == 403
    for role in ("admin", "secretary"):
        login(current, role, role)
        assert create_employee(client).status_code == 200
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM employee_notifications")).scalar_one() == 0


def test_notification_failure_rolls_back_employee_creation(api, monkeypatch):
    client, current, engine = api

    def fail(*args):
        raise RuntimeError("test failure")

    monkeypatch.setattr(companies, "notify_employee_created", fail)
    assert create_employee(client).status_code == 500
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM patients")).scalar_one() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM users WHERE role = 'patient'")).scalar_one() == 1


def test_unread_count_is_not_limited_to_recent_fifty(api):
    client, current, engine = api
    with engine.begin() as conn:
        for i in range(55):
            conn.execute(text("INSERT INTO patients (id, company_id) VALUES (:id, 'company-a')"), {"id": str(i)})
            conn.execute(text("""
                INSERT INTO employee_notifications (id, recipient_user_id, patient_id, company_id, created_at)
                VALUES (:id, 'sec-a', :id, 'company-a', UTC_TIMESTAMP())
            """), {"id": str(i)})
    login(current, "sec-a", "secretary")
    result = client.get("/notifications").json()
    assert len(result["notifications"]) == 50
    assert result["unread_count"] == 55
    client.patch("/notifications/read-all")
    assert client.get("/notifications").json()["unread_count"] == 0


def test_support_sender_for_old_and_new_tickets(api):
    client, current, engine = api
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO support_tickets (id, subject, body, status, user_id, user_role)
            VALUES ('old', 'Antiguo', 'Consulta', 'pending', 'owner', 'company'),
                   ('patient-ticket', 'Paciente', 'Consulta', 'pending', 'patient', 'patient'),
                   ('unlinked', 'Sin empresa', 'Consulta', 'pending', 'missing', 'company')
        """))
    result = client.post("/support/tickets", json={"subject": "Nuevo", "body": "Consulta"})
    assert result.status_code == 200
    assert result.json()["company_name"] == "Empresa Ejemplo SA"
    assert client.get("/support/my-tickets").json()["total"] == 2
    assert client.get("/support/tickets/patient-ticket").status_code == 403

    login(current, "sec-a", "secretary")
    tickets = {ticket["id"]: ticket for ticket in client.get("/support/tickets").json()["tickets"]}
    assert tickets["old"]["company_name"] == "Empresa Ejemplo SA"
    assert tickets["patient-ticket"]["company_name"] is None
    assert tickets["unlinked"]["company_name"] is None
    assert client.get("/support/tickets/old").json()["company_name"] == "Empresa Ejemplo SA"
    response = client.patch("/support/tickets/old", json={"response": "Resuelto"})
    assert response.status_code == 200
    assert response.json()["company_name"] == "Empresa Ejemplo SA"
    assert response.json()["status"] == "answered"
