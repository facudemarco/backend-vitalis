"""Private psychophysical medical records for Vitalis staff only."""
import json
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import column, select, table, text

from auth.authentication import require_roles
from Database.getConnection import getConnectionForLogin
from models.user import UserSchema

router = APIRouter(
    prefix="/medical-records-psychophysical",
    tags=["Internal psychophysical medical records"],
)

StaffRole = Depends(require_roles("admin", "secretary", "professional"))


class PsychophysicalRecordInput(BaseModel):
    record_data: dict[str, Any] = Field(default_factory=dict)
    status: Literal["draft", "completed"] = "draft"


class PsychophysicalRecordPatch(BaseModel):
    changes: dict[str, Any] = Field(default_factory=dict)
    original_values: dict[str, Any] = Field(default_factory=dict)
    status: Literal["draft", "completed"] | None = None
    original_status: Literal["draft", "completed"] | None = None


def _format_record(row: Any) -> dict[str, Any]:
    result = dict(row)
    raw_data = result.get("record_data")
    if isinstance(raw_data, str):
        try:
            result["record_data"] = json.loads(raw_data)
        except json.JSONDecodeError:
            result["record_data"] = {}
    if result.get("created_at"):
        result["created_at"] = str(result["created_at"])
    if result.get("updated_at"):
        result["updated_at"] = str(result["updated_at"])
    return result


@router.get("/patient/{patient_id}")
async def list_patient_records(
    patient_id: str,
    current_user: UserSchema = StaffRole,
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    try:
        patient = db.execute(
            text("SELECT id FROM patients WHERE id = :patient_id"),
            {"patient_id": patient_id},
        ).mappings().first()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient not found")
        rows = db.execute(
            text("""
                SELECT id, patient_id, record_data, status, created_by_user_id,
                       updated_by_user_id, created_at, updated_at
                FROM medical_record_psychotechnical
                WHERE patient_id = :patient_id
                ORDER BY created_at DESC
            """),
            {"patient_id": patient_id},
        ).mappings().all()
        return [_format_record(row) for row in rows]
    finally:
        db.close()


@router.post("/patient/{patient_id}", status_code=201)
async def create_patient_record(
    patient_id: str,
    payload: PsychophysicalRecordInput,
    current_user: UserSchema = StaffRole,
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    try:
        patient = db.execute(
            text("SELECT id FROM patients WHERE id = :patient_id"),
            {"patient_id": patient_id},
        ).mappings().first()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient not found")
        record_id = str(uuid.uuid4())
        db.execute(
            text("""
                INSERT INTO medical_record_psychotechnical
                    (id, patient_id, record_data, status, created_by_user_id)
                VALUES
                    (:id, :patient_id, :record_data, :status, :created_by_user_id)
            """),
            {
                "id": record_id,
                "patient_id": patient_id,
                "record_data": json.dumps(payload.record_data, ensure_ascii=False),
                "status": payload.status,
                "created_by_user_id": str(current_user.id),
            },
        )
        db.commit()
        row = db.execute(
            text("""
                SELECT id, patient_id, record_data, status, created_by_user_id,
                       updated_by_user_id, created_at, updated_at
                FROM medical_record_psychotechnical WHERE id = :id
            """),
            {"id": record_id},
        ).mappings().first()
        return _format_record(row)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="No se pudo guardar la ficha psicofísica.") from exc
    finally:
        db.close()


@router.put("/{record_id}")
async def update_patient_record(
    record_id: str,
    payload: PsychophysicalRecordInput,
    current_user: UserSchema = StaffRole,
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    try:
        exists = db.execute(
            text("SELECT id FROM medical_record_psychotechnical WHERE id = :id"),
            {"id": record_id},
        ).mappings().first()
        if not exists:
            raise HTTPException(status_code=404, detail="Psychophysical record not found")
        db.execute(
            text("""
                UPDATE medical_record_psychotechnical
                SET record_data = :record_data,
                    status = :status,
                    updated_by_user_id = :updated_by_user_id
                WHERE id = :id
            """),
            {
                "id": record_id,
                "record_data": json.dumps(payload.record_data, ensure_ascii=False),
                "status": payload.status,
                "updated_by_user_id": str(current_user.id),
            },
        )
        db.commit()
        row = db.execute(
            text("""
                SELECT id, patient_id, record_data, status, created_by_user_id,
                       updated_by_user_id, created_at, updated_at
                FROM medical_record_psychotechnical WHERE id = :id
            """),
            {"id": record_id},
        ).mappings().first()
        return _format_record(row)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="No se pudo actualizar la ficha psicofísica.") from exc
    finally:
        db.close()



@router.patch("/{record_id}")
async def patch_patient_record(
    record_id: str,
    payload: PsychophysicalRecordPatch,
    current_user: UserSchema = StaffRole,
):
    """Merge only edited fields, holding a row lock while checking concurrent edits."""
    if set(payload.changes) != set(payload.original_values):
        raise HTTPException(status_code=422, detail="Provide the original value of every edited field")
    if (payload.status is None) != (payload.original_status is None):
        raise HTTPException(status_code=422, detail="Provide the original status when changing status")

    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    try:
        records = table(
            "medical_record_psychotechnical",
            *[column(name) for name in ("id", "patient_id", "record_data", "status", "created_by_user_id",
                                        "updated_by_user_id", "created_at", "updated_at")],
        )
        row = db.execute(select(records).where(records.c.id == record_id).with_for_update()).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Psychophysical record not found")
        current = _format_record(row)
        data = current.get("record_data")
        if not isinstance(data, dict):
            raise HTTPException(status_code=409, detail="La ficha contiene datos históricos incompatibles.")
        conflicts = [
            key for key, value in payload.changes.items()
            if data.get(key) != payload.original_values[key] and data.get(key) != value
        ]
        if payload.status is not None and current["status"] not in (payload.original_status, payload.status):
            conflicts.append("status")
        if conflicts:
            raise HTTPException(status_code=409, detail={"message": "Otro profesional modificó estos campos.", "fields": conflicts})

        if payload.changes or payload.status is not None:
            merged = {**data, **payload.changes}
            db.execute(text("""
                UPDATE medical_record_psychotechnical
                SET record_data = :record_data, status = :status,
                    updated_by_user_id = :updated_by_user_id
                WHERE id = :id
            """), {
                "id": record_id, "record_data": json.dumps(merged, ensure_ascii=False),
                "status": payload.status if payload.status is not None else current["status"],
                "updated_by_user_id": str(current_user.id),
            })
            row = db.execute(select(records).where(records.c.id == record_id)).mappings().first()
            current = _format_record(row)
        db.commit()
        return current
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="No se pudo actualizar la ficha psicofísica.") from exc
    finally:
        db.close()
