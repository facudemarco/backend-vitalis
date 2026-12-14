"""Real HTTP create/update regressions with a disposable SQLite database."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from typing import get_args

from pydantic import BaseModel
from models.medical_record import MedicalRecordFullRequest, MedicalRecordFullResponse

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, inspect, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from auth.authentication import require_active_user
from routers import medical_records
from services import medical_record_validation as validation


class MedicalRecordSaveTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        # SQLite does not accept MySQL fractional-second CURRENT_TIMESTAMP syntax.
        @event.listens_for(self.engine, "before_cursor_execute", retval=True)
        def sqlite_timestamp(_conn, _cursor, statement, parameters, _context, _many):
            return statement.replace("CURRENT_TIMESTAMP(6)", "CURRENT_TIMESTAMP"), parameters
        with self.engine.begin() as db:
            db.execute(text("CREATE TABLE patients (id TEXT PRIMARY KEY, company_id TEXT, user_id TEXT, patient_status TEXT)"))
            db.execute(text("INSERT INTO patients VALUES ('patient', NULL, 'patient-user', 'En Proceso')"))
            db.execute(text("CREATE TABLE medical_record (id TEXT PRIMARY KEY, patient_id TEXT, updated_at TEXT)"))
            db.execute(text("CREATE TABLE medical_record_data (id TEXT PRIMARY KEY, medical_record_id TEXT, complete_name TEXT, company_name TEXT, dni INTEGER, date_of_birthday TEXT, civil_status TEXT, sons INTEGER, phone INTEGER, education_level TEXT, sector TEXT, age TEXT)"))
        self.schema_missing = False
        self.phone_bigint = True
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        self.addCleanup(self.engine.dispose)
        for target, value in (
            ("getConnectionForLogin", lambda: Session(self.engine)),
            ("SIGNATURES_DIR", Path(self.files.name)),
            ("DATA_IMAGES_DIR", Path(self.files.name)),
        ):
            patcher = patch.object(medical_records, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        def schema(_db, table):
            # Model the MySQL metadata for the otherwise real SQLite tables.
            columns = []
            for col in inspect(_db.connection()).get_columns(table):
                name = col["name"]
                if self.schema_missing and name in ("education_level", "sector"):
                    continue
                numeric = name == "phone"
                columns.append({"COLUMN_NAME": name, "COLUMN_TYPE": "bigint" if self.phone_bigint else "int(11)",
                    "DATA_TYPE": ("bigint" if self.phone_bigint else "int") if numeric else "varchar",
                    "IS_NULLABLE": "NO" if name == "id" else "YES", "COLUMN_DEFAULT": None, "EXTRA": "",
                    "CHARACTER_MAXIMUM_LENGTH": None if numeric else 255})
            return columns
        patcher = patch.object(validation, "get_section_schema", schema)
        patcher.start()
        self.addCleanup(patcher.stop)
        app = FastAPI()
        app.include_router(medical_records.router)
        app.dependency_overrides[require_active_user] = lambda: SimpleNamespace(id="admin", role="admin", is_active=True)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def save(self, data, record_id=None, image=False):
        payload = {"patient_id": "patient", "data": json.dumps({"medical_record_data": data})}
        files = {"data_img": ("test.png", b"fake-image", "image/png")} if image else None
        return self.client.request("PUT" if record_id else "POST", f"/medical-records/{record_id or ''}", data=payload, files=files)

    def test_personal_data_survives_create_update_and_reload(self):
        data = {"complete_name": "Paciente prueba", "company_name": "Empresa", "dni": 12345678,
                "date_of_birthday": "01/02/1990", "civil_status": "Soltero", "age": "35", "sons": 2}
        created = self.save(data)
        self.assertEqual(created.status_code, 200, created.text)
        record_id = created.json()["id"]
        read = self.client.get("/medical-records/patient/patient")
        self.assertEqual(read.status_code, 200, read.text)
        for field, value in data.items():
            self.assertEqual(read.json()[0]["medical_record_data"][field], value)
        data.update({"complete_name": "Otro nombre", "dni": 23456789,
                     "date_of_birthday": "03/04/1991", "civil_status": "", "sons": 0})
        updated = self.save(data, record_id=record_id)
        self.assertEqual(updated.status_code, 200, updated.text)
        read = self.client.get("/medical-records/patient/patient")
        self.assertEqual(read.status_code, 200, read.text)
        data["civil_status"] = None
        for field, value in data.items():
            self.assertEqual(read.json()[0]["medical_record_data"][field], value)

    def test_silent_corruption_rolls_back_create_and_update(self):
        with self.engine.begin() as db:
            db.execute(text("CREATE TRIGGER damage_insert AFTER INSERT ON medical_record_data BEGIN UPDATE medical_record_data SET complete_name = NULL WHERE id = NEW.id; END"))
        response = self.save({"complete_name": "Prueba"})
        self.assertEqual(response.status_code, 503)
        with self.engine.begin() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM medical_record")).scalar(), 0)
            db.execute(text("DROP TRIGGER damage_insert"))
        created = self.save({"complete_name": "Anterior"})
        self.assertEqual(created.status_code, 200)
        with self.engine.begin() as db:
            db.execute(text("CREATE TRIGGER damage_update AFTER UPDATE ON medical_record_data BEGIN UPDATE medical_record_data SET complete_name = NULL WHERE id = NEW.id; END"))
        response = self.save({"complete_name": "Nuevo"}, record_id=created.json()["id"])
        self.assertEqual(response.status_code, 503)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT complete_name FROM medical_record_data")).scalar(), "Anterior")

    def test_duplicate_rows_prevent_ambiguous_update_and_roll_back(self):
        created = self.save({"complete_name": "Anterior"})
        record_id = created.json()["id"]
        with self.engine.begin() as db:
            db.execute(text("INSERT INTO medical_record_data (id, medical_record_id, complete_name) VALUES ('duplicate', :rid, 'Anterior')"), {"rid": record_id})
        response = self.save({"complete_name": "Nuevo"}, record_id=record_id)
        self.assertEqual(response.status_code, 503)
        with self.engine.connect() as db:
            names = db.execute(text("SELECT complete_name FROM medical_record_data WHERE medical_record_id = :rid"), {"rid": record_id}).scalars().all()
        self.assertEqual(names, ["Anterior", "Anterior"])

    def test_unknown_fields_are_rejected_before_writing(self):
        response = self.save({"complete_name": "Prueba", "unknown_field": "value"})
        self.assertEqual(response.status_code, 422)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM medical_record")).scalar(), 0)

    def test_literal_string_is_preserved(self):
        response = self.save({"complete_name": "string"})
        self.assertEqual(response.status_code, 200)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT complete_name FROM medical_record_data")).scalar(), "string")

    def test_create_with_empty_education_and_large_phone_succeeds(self):
        response = self.save({"education_level": "", "sector": "Mecánica", "phone": 2475425992})
        self.assertEqual(response.status_code, 200, response.text)
        with self.engine.connect() as db:
            row = db.execute(text("SELECT phone,education_level,sector FROM medical_record_data")).mappings().one()
        self.assertEqual(row["phone"], 2475425992)
        self.assertIsNone(row["education_level"])
        self.assertEqual(row["sector"], "Mecánica")

    def test_update_can_clear_education_and_preserve_large_phone(self):
        created = self.save({"education_level": "Terciarios", "phone": 2475425992})
        response = self.save({"education_level": "", "phone": 2475425992}, record_id=created.json()["id"])
        self.assertEqual(response.status_code, 200, response.text)
        with self.engine.connect() as db:
            self.assertIsNone(db.execute(text("SELECT education_level FROM medical_record_data")).scalar())

    def test_missing_columns_fail_before_parent_or_image_is_written(self):
        self.schema_missing = True
        with self.assertLogs(validation.logger, level="ERROR"):
            response = self.save({"education_level": None, "sector": "Prueba"}, image=True)
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(response.json()["detail"]["code"], "medical_record_schema_outdated")
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM medical_record")).scalar(), 0)
        self.assertEqual(list(Path(self.files.name).iterdir()), [])

    def test_int_phone_overflow_is_detected_before_insert(self):
        self.phone_bigint = False
        with self.assertLogs(validation.logger, level="ERROR"):
            response = self.save({"phone": 2475425992})
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(response.json()["detail"]["code"], "medical_record_schema_outdated")

    def test_failed_update_preserves_saved_data(self):
        created = self.save({"complete_name": "Nombre previo", "education_level": "Primarios"})
        self.schema_missing = True
        with self.assertLogs(validation.logger, level="ERROR"):
            response = self.save({"complete_name": "Otro nombre", "education_level": "Secundarios"}, record_id=created.json()["id"])
        self.assertEqual(response.status_code, 503)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT complete_name FROM medical_record_data")).scalar(), "Nombre previo")

    def test_invalid_education_is_still_a_validation_error(self):
        self.assertEqual(self.save({"education_level": "Otra opción"}).status_code, 422)

    def test_age_persists_as_text_on_create_and_update(self):
        response = self.save({"age": "28 años"})
        self.assertEqual(response.status_code, 200, response.text)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT age FROM medical_record_data")).scalar(), "28")
        updated = self.save({"age": "150 años"}, record_id=response.json()["id"])
        self.assertEqual(updated.status_code, 200, updated.text)
        with self.engine.connect() as db:
            row = db.execute(text("SELECT age FROM medical_record_data")).scalar()
        self.assertEqual(row, "150")

    def test_out_of_range_age_cannot_create_a_record(self):
        self.assertEqual(self.save({"age": "151"}).status_code, 422)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM medical_record")).scalar(), 0)

    def test_every_clinical_section_survives_create_read_and_update(self):
        """Exercise the real HTTP handlers with every current schema field.

        This disposable schema proves serialization, not a production migration.
        New model fields automatically participate in the round trip.
        """
        def model_for(annotation):
            return next((t for t in (annotation, *get_args(annotation))
                         if isinstance(t, type) and issubclass(t, BaseModel)), None)

        def scalar_type(annotation):
            return next((t for t in (annotation, *get_args(annotation))
                         if t in (str, int, float, bool)), str)

        with self.engine.begin() as db:
            for table, info in MedicalRecordFullResponse.model_fields.items():
                model = model_for(info.annotation)
                if not model or not table.startswith("medical_record_"):
                    continue
                if table == "medical_record_data":
                    db.execute(text("DROP TABLE medical_record_data"))
                columns = []
                for name, field in model.model_fields.items():
                    kind = scalar_type(field.annotation)
                    sql_type = "REAL" if kind is float else "INTEGER" if kind in (int, bool) else "TEXT"
                    columns.append(f'"{name}" {sql_type}' + (" PRIMARY KEY" if name == "id" else ""))
                db.execute(text(f'CREATE TABLE IF NOT EXISTS "{table}" ({", ".join(columns)})'))

        def fixture(updated=False):
            sections = {}
            for table, info in MedicalRecordFullRequest.model_fields.items():
                model = model_for(info.annotation)
                if not model or table == "medical_record_data_img":
                    continue
                values = {}
                for name, field in model.model_fields.items():
                    if name in ("id", "medical_record_id", "created_at"):
                        continue
                    kind = scalar_type(field.annotation)
                    values[name] = not updated if kind is bool else 42 if kind is int else 42.5 if kind is float else "Actualizado" if updated else "Prueba ficticia"
                    if name == "education_level":
                        values[name] = None if updated else "Primarios"
                    if name == "age" and table == "medical_record_data":
                        values[name] = "150" if updated else "35"
                sections[table] = values
            return sections

        record_id = None
        for updated in (False, True):
            expected = fixture(updated)
            response = self.client.request("PUT" if updated else "POST", f"/medical-records/{record_id or ''}",
                data={"patient_id": "patient", "data": json.dumps(expected)})
            self.assertEqual(response.status_code, 200, response.text)
            record_id = response.json().get("id", record_id)
            read = self.client.get("/medical-records/patient/patient")
            self.assertEqual(read.status_code, 200, read.text)
            actual = read.json()[0]
            for section, fields in expected.items():
                for name, value in fields.items():
                    with self.subTest(updated=updated, section=section, field=name):
                        self.assertEqual(actual[section][name], value)

    def test_clinical_units_survive_real_save_and_read(self):
        with self.engine.begin() as db:
            db.execute(text("CREATE TABLE medical_record_clinical_exam (id TEXT PRIMARY KEY, medical_record_id TEXT, talla REAL, peso REAL, saturacion REAL, imc REAL, ta_min REAL, ta_max REAL)"))
        values={"talla":"175cm","peso":"80kg","saturacion":"99%","imc":"20,15","ta_min":"80mmhg","ta_max":"120 mmHg"}
        response=self.client.post("/medical-records/",data={"patient_id":"patient","data":json.dumps({"medical_record_clinical_exam":values})})
        self.assertEqual(response.status_code,200,response.text)
        with self.engine.connect() as db:
            actual=db.execute(text("SELECT talla,peso,saturacion,imc,ta_min,ta_max FROM medical_record_clinical_exam")).mappings().one()
        self.assertEqual(dict(actual),dict(zip(values,[175,80,99,20.15,80,120])))
        values["imc"]="20.123"
        rejected=self.client.put("/medical-records/"+response.json()["id"],data={"patient_id":"patient","data":json.dumps({"medical_record_clinical_exam":values})})
        self.assertEqual(rejected.status_code,422,rejected.text)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT imc FROM medical_record_clinical_exam")).scalar(),20.15)

    def test_account_change_is_rejected_before_creating_or_updating_a_record(self):
        payload={"patient_id":"patient","editor_user_id":"another-editor","data":json.dumps({"medical_record_data":{"complete_name":"No guardar"}})}
        response=self.client.post("/medical-records/",data=payload)
        self.assertEqual(response.status_code,409,response.text)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM medical_record")).scalar(),0)
        created=self.save({"complete_name":"Nombre previo"})
        response=self.client.put("/medical-records/"+created.json()["id"],data=payload)
        self.assertEqual(response.status_code,409,response.text)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(text("SELECT complete_name FROM medical_record_data")).scalar(),"Nombre previo")