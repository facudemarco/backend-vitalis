"""HTTP regressions for calendar bookings with an unregistered patient."""
import os
from types import SimpleNamespace
from unittest.mock import patch

for key, value in {"USER": "test", "PASSWORD": "test", "HOST": "127.0.0.1", "PORT": "3306", "DATABASE": "test"}.items():
    os.environ.setdefault(key, value)

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from auth.authentication import require_active_user
from routers import appointments


class TestNewPatientAppointment:
    def setup_method(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        with self.engine.begin() as db:
            db.execute(text("""
                CREATE TABLE patients (
                    id TEXT PRIMARY KEY, first_name TEXT, last_name TEXT, dni INTEGER,
                    date_of_birth TEXT, phone TEXT, address TEXT, social_security TEXT,
                    company_id TEXT, user_id TEXT, patient_status TEXT
                )
            """))
            db.execute(text("""
                CREATE TABLE appointments (
                    id TEXT PRIMARY KEY, patient_id TEXT, created_by_user_id TEXT,
                    company_id TEXT, start_at DATETIME, end_at DATETIME,
                    active_slot DATETIME UNIQUE, status TEXT, exam_type TEXT, payment_method TEXT, payment_amount NUMERIC, booking_phone TEXT, payment_status TEXT
                )
            """))
        self.config_patch = patch.dict(os.environ, {"VITALIS_PRICE_TRANSFERENCIA": "100", "VITALIS_PRICE_EFECTIVO": "120",
            "VITALIS_PRICE_ECHEQ": "130", "VITALIS_PAYMENT_ALIAS": "test.alias", "VITALIS_PAYMENT_WHATSAPP": "12345"})
        self.config_patch.start()
        self.user = SimpleNamespace(id="staff-user", role="admin", is_active=True)
        app = FastAPI()
        app.include_router(appointments.router)
        app.dependency_overrides[require_active_user] = lambda: self.user
        self.client = TestClient(app)
        self.connection_patch = patch.object(appointments, "getConnectionForLogin", lambda: Session(self.engine))
        self.connection_patch.start()

    def teardown_method(self):
        self.connection_patch.stop()
        self.config_patch.stop()
        self.client.close()
        self.engine.dispose()

    @staticmethod
    def payload(**changes):
        values = {
            "new_patient": {
                "first_name": "Ana", "last_name": "García", "dni": "40123456",
                "date_of_birth": "1990-05-12", "phone": "+54 9 11 5555-1234",
            },
            "date": "2030-01-02",
            "time": "06:00", "phone": "12345", "payment_method": "transferencia",
        }
        values.update(changes)
        return values

    def count(self, table):
        with self.engine.connect() as db:
            return db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()

    def test_admin_books_new_patient_without_creating_login_user(self):
        response = self.client.post("/appointments", json=self.payload())

        assert response.status_code == 200, response.text
        assert response.json()["patient_created"] is True
        assert self.count("patients") == 1
        assert self.count("appointments") == 1
        with self.engine.connect() as db:
            patient = db.execute(text("SELECT * FROM patients")).mappings().one()
        assert patient["user_id"] is None
        assert patient["company_id"] is None
        assert patient["patient_status"] == "En proceso"
        assert patient["phone"] == "+54 9 11 5555-1234"

    def test_secretary_can_book_new_patient(self):
        self.user.role = "secretary"
        response = self.client.post("/appointments", json=self.payload())
        assert response.status_code == 200, response.text

    def test_other_roles_cannot_register_new_patient(self):
        self.user.role = "company"
        response = self.client.post("/appointments", json=self.payload())
        assert response.status_code == 403
        assert self.count("patients") == 0
        assert self.count("appointments") == 0

    def test_duplicate_dni_requires_selecting_existing_patient(self):
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO patients (id, dni) VALUES ('existing', 40123456)"))
        response = self.client.post("/appointments", json=self.payload())
        assert response.status_code == 409
        assert "Ya existe un paciente" in response.json()["detail"]
        assert self.count("patients") == 1
        assert self.count("appointments") == 0

    def test_conflicting_slot_rolls_back_new_patient(self):
        with self.engine.begin() as db:
            db.execute(text("""
                INSERT INTO appointments (id, active_slot, status)
                VALUES ('booked', '2030-01-02 06:00:00', 'booked')
            """))
        response = self.client.post("/appointments", json=self.payload())
        assert response.status_code == 409
        assert self.count("patients") == 0
        assert self.count("appointments") == 1

    def test_dni_must_be_numeric(self):
        response = self.client.post("/appointments", json=self.payload(new_patient={
            "first_name": "Ana", "last_name": "García", "dni": "12A",
            "date_of_birth": "1990-05-12", "phone": "123",
        }))
        assert response.status_code == 422
        assert self.count("patients") == 0


    def test_payment_is_required_and_can_be_confirmed_by_staff(self):
        assert self.client.post("/appointments", json=self.payload()).status_code == 200
        with self.engine.connect() as db:
            row = db.execute(text("SELECT id, payment_status, payment_amount FROM appointments")).mappings().first()
        assert row["payment_status"] == "pending"
        self.user.role = "patient"
        assert self.client.post(f"/appointments/{row['id']}/confirm-payment").status_code == 403
        self.user.role = "secretary"
        assert self.client.post(f"/appointments/{row['id']}/confirm-payment").status_code == 200

    def test_missing_payment_rejected(self):
        assert self.client.post("/appointments", json=self.payload(payment_method=None)).status_code == 422
        assert self.count("appointments") == 0
