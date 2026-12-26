"""Verify submitted clinical values within the write transaction, without logging data."""
from datetime import date, datetime
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel

from services.medical_record_sections import read_unique_sections

IGNORED_SECTIONS = {
    "medical_record_data_img", "medical_record_signatures",
    "medical_record_laboral_signatures", "medical_record_patient_signatures",
    "medical_record_medical_responsable_signatures",
}
SERVER_FIELDS = {"id", "medical_record_id"}


def reject_unknown_fields(raw, model):
    if not isinstance(raw, dict) or not isinstance(model, BaseModel):
        return
    fields = type(model).model_fields
    # Older clients echo these read-only signature metadata sections. Signature
    # uploads are sent separately as files and do not use these response fields.
    response_only = {"medical_record_patient_signatures", "medical_record_medical_responsable_signatures"} if type(model).__name__ == "MedicalRecordFullRequest" else set()
    if set(raw) - set(fields) - response_only:
        raise HTTPException(status_code=422, detail={
            "code": "medical_record_unknown_fields",
            "message": "La ficha contiene campos que el servidor no reconoce. Actualizá la aplicación o contactá a administración.",
        })
    for name, value in raw.items():
        if name in response_only:
            continue
        child = getattr(model, name)
        if isinstance(value, dict) and isinstance(child, BaseModel):
            reject_unknown_fields(value, child)


def _equal(expected, actual):
    if expected is None:
        return actual is None
    if isinstance(actual, (datetime, date)):
        return str(expected) == actual.isoformat()
    if isinstance(expected, bool):
        return actual in (0, 1, False, True) and bool(actual) == expected
    if isinstance(expected, (int, float, Decimal)) and not isinstance(expected, bool):
        try:
            return Decimal(str(expected)) == Decimal(str(actual))
        except Exception:
            return False
    return expected == actual


def verify_persisted(db, record_id, payload):
    expected = {}
    for table, fields in payload.items():
        if table in IGNORED_SECTIONS or not table.startswith("medical_record_") or not isinstance(fields, dict):
            continue
        values = {name: value for name, value in fields.items() if name not in SERVER_FIELDS}
        if values:
            expected[table] = values
    if not expected:
        return
    # Multiple rows make GET's LIMIT 1 ambiguous; never confirm that save.
    saved = read_unique_sections(db, record_id, list(expected))
    if saved is None or any(
        not _equal(value, saved[table].get(name))
        for table, values in expected.items() for name, value in values.items()
    ):
        raise HTTPException(status_code=503, detail={
            "code": "medical_record_persistence_mismatch",
            "message": "No se pudo confirmar el guardado completo. El borrador se conserva; contactá a administración.",
        })
