from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
import uuid
import os
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from auth.authentication import require_active_user
from Database.getConnection import getConnectionForLogin
from models.user import UserSchema

router = APIRouter(prefix="/appointments", tags=["Appointments"])
SLOT_MINUTES = 30
OPENING = time(6, 0)
LAST_START = time(12, 30)
ExamType = Literal["preocupacional", "psicofisico", "psicotecnico"]
PaymentMethod = Literal["transferencia", "efectivo", "echeq"]
EXAM_DAYS = {"preocupacional": (0, 1, 3), "psicofisico": (2, 4), "psicotecnico": (2, 4)}
PAYMENT_EXAMS = ("psicofisico", "psicotecnico")


class PaymentSettings(BaseModel):
    show_prices: bool = False
    transferencia: Decimal | None = None
    efectivo: Decimal | None = None
    echeq: Decimal | None = None
    alias: str = ""
    whatsapp: str = ""

    @field_validator("transferencia", "efectivo", "echeq")
    @classmethod
    def validate_price(cls, value):
        if value is not None and (not value.is_finite() or value <= 0 or value > Decimal("9999999999.99") or value.as_tuple().exponent < -2):
            raise ValueError("El precio debe ser positivo y tener hasta dos decimales")
        return value


def settings_response(config):
    return {"show_prices": config["show_prices"], "alias": config["alias"], "whatsapp": config["whatsapp"],
            **{method: config["prices"].get(method) for method in ("transferencia", "efectivo", "echeq")}}


def payment_config(db):
    row = db.execute(text("SELECT show_prices, transferencia, efectivo, echeq, alias, whatsapp FROM appointment_payment_settings WHERE id = 1")).mappings().first()
    if not row:
        return {"show_prices": False, "prices": {}, "alias": "", "whatsapp": ""}
    return {"show_prices": bool(row["show_prices"]),
            "prices": {method: str(row[method]) for method in ("transferencia", "efectivo", "echeq") if row[method] is not None},
            "alias": row["alias"] or "", "whatsapp": row["whatsapp"] or ""}


class AppointmentNewPatient(BaseModel):
    first_name: str
    last_name: str
    dni: str
    date_of_birth: date
    phone: str

    @field_validator("first_name", "last_name", "dni", "phone")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Este dato es obligatorio")
        return value

    @field_validator("dni")
    @classmethod
    def validate_dni(cls, value: str) -> str:
        if not value.isdigit():
            raise ValueError("El DNI debe contener solo números")
        return value


class AppointmentCreate(BaseModel):
    patient_id: str | None = None
    new_patient: AppointmentNewPatient | None = None
    date: date
    time: str
    exam_type: ExamType = "psicofisico"
    phone: str | None = None
    payment_method: PaymentMethod | None = None


def _db():
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="No se pudo conectar con la base de datos")
    return db


def _company_id(db, user_id):
    row = db.execute(text("SELECT id FROM companies WHERE owner_user_id = :uid"), {"uid": user_id}).mappings().first()
    return str(row["id"]) if row else None


def _slot_start(slot_date: date, slot_time: str, exam_type: ExamType = "psicofisico") -> datetime:
    try:
        parsed = time.fromisoformat(slot_time)
    except ValueError:
        raise HTTPException(status_code=422, detail="El horario seleccionado no es válido")
    if slot_date.weekday() not in EXAM_DAYS[exam_type]:
        raise HTTPException(status_code=422, detail="El tipo de examen no corresponde a ese día")
    if parsed < OPENING or parsed > LAST_START or (parsed.minute not in (0, 30)) or parsed.second or parsed.microsecond:
        raise HTTPException(status_code=422, detail="Elegí un turno entre las 6:00 y las 12:30, cada 30 minutos")
    start_at = datetime.combine(slot_date, parsed)
    now_ar = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).replace(tzinfo=None)
    if start_at <= now_ar:
        raise HTTPException(status_code=422, detail="No se pueden reservar turnos en el pasado")
    return start_at


def _format(row):
    return {
        "id": str(row["id"]),
        "patient_id": str(row["patient_id"]),
        "patient_name": f"{row['first_name']} {row['last_name']}".strip(),
        "dni": row["dni"],
        "phone": row["phone"],
        "email": row["email"],
        "company_id": str(row["company_id"]) if row["company_id"] else None,
        "company_name": row["company_name"],
        "start_at": row["start_at"].strftime("%Y-%m-%dT%H:%M:%S"),
        "end_at": row["end_at"].strftime("%Y-%m-%dT%H:%M:%S"),
        "status": row["status"],
        "exam_type": row["exam_type"], "payment_method": row["payment_method"],
        "payment_amount": str(row["payment_amount"]) if row["payment_amount"] is not None else None,
        "booking_phone": row["booking_phone"], "payment_status": row["payment_status"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
    }


@router.get("/patients")
async def appointment_patients(current_user: UserSchema = Depends(require_active_user)):
    """Patients eligible for booking, scoped to the caller's role and company."""
    db = _db()
    try:
        if current_user.role == "patient":
            rows = db.execute(text("""
                SELECT p.id, p.first_name, p.last_name, p.dni, p.phone, p.user_id,
                       p.company_id, c.name AS company_name
                FROM patients p LEFT JOIN companies c ON c.id = p.company_id
                WHERE p.user_id = :uid
            """), {"uid": current_user.id}).mappings().all()
        elif current_user.role == "company":
            company_id = _company_id(db, current_user.id)
            if not company_id:
                return []
            rows = db.execute(text("""
                SELECT p.id, p.first_name, p.last_name, p.dni, p.phone, p.user_id,
                       p.company_id, c.name AS company_name
                FROM patients p LEFT JOIN companies c ON c.id = p.company_id
                WHERE p.company_id = :cid ORDER BY p.last_name, p.first_name
            """), {"cid": company_id}).mappings().all()
        elif current_user.role in ("admin", "secretary"):
            rows = db.execute(text("""
                SELECT p.id, p.first_name, p.last_name, p.dni, p.phone, p.user_id,
                       p.company_id, c.name AS company_name
                FROM patients p LEFT JOIN companies c ON c.id = p.company_id
                ORDER BY p.last_name, p.first_name
            """)).mappings().all()
        else:
            raise HTTPException(status_code=403, detail="No tenés permiso para gestionar turnos")
        return [{"id": str(r["id"]), "first_name": r["first_name"], "last_name": r["last_name"],
                 "dni": r["dni"], "phone": r["phone"], "company_id": str(r["company_id"]) if r["company_id"] else None,
                 "company_name": r["company_name"]}
                for r in rows]
    finally:
        db.close()


@router.get("/payment-config")
async def get_payment_config(current_user: UserSchema = Depends(require_active_user)):
    db = _db()
    try:
        config = payment_config(db)
        if not config["show_prices"]:
            config["prices"] = {}
        return {**config, "complementary_extra": True}
    finally:
        db.close()


@router.get("/payment-settings")
async def get_payment_settings(current_user: UserSchema = Depends(require_active_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Solo administración puede configurar precios")
    db = _db()
    try:
        return settings_response(payment_config(db))
    finally:
        db.close()


@router.put("/payment-settings")
async def update_payment_settings(payload: PaymentSettings, current_user: UserSchema = Depends(require_active_user)):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Solo administración puede configurar precios")
    if payload.show_prices and any(getattr(payload, key) is None for key in ("transferencia", "efectivo", "echeq")):
        raise HTTPException(status_code=422, detail="Completá los tres precios antes de habilitarlos")
    db = _db()
    try:
        values = {**payload.model_dump(), "alias": payload.alias.strip(), "whatsapp": payload.whatsapp.strip()}
        for method in ("transferencia", "efectivo", "echeq"):
            if values[method] is not None:
                values[method] = str(values[method])
        exists = db.execute(text("SELECT id FROM appointment_payment_settings WHERE id = 1")).first()
        if not exists:
            db.execute(text("INSERT INTO appointment_payment_settings (id, show_prices) VALUES (1, 0)"))
        db.execute(text("""
            UPDATE appointment_payment_settings SET show_prices = :show_prices,
              transferencia = :transferencia, efectivo = :efectivo, echeq = :echeq,
              alias = :alias, whatsapp = :whatsapp WHERE id = 1
        """), values)
        db.commit()
        return settings_response(payment_config(db))
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/available")
async def available_slots(day: date = Query(..., alias="date"), exam_type: ExamType = "psicofisico", current_user: UserSchema = Depends(require_active_user)):
    if current_user.role not in ("admin", "secretary", "company", "patient"):
        raise HTTPException(status_code=403, detail="No tenés permiso para consultar turnos")
    if day.weekday() not in EXAM_DAYS[exam_type]:
        return {"date": day.isoformat(), "slots": []}
    db = _db()
    try:
        booked = db.execute(text("SELECT active_slot FROM appointments WHERE active_slot >= :start AND active_slot < :end"), {
            "start": datetime.combine(day, OPENING), "end": datetime.combine(day, time(13, 0)),
        }).scalars().all()
        booked_times = {value.strftime("%H:%M") for value in booked if value}
        slots = []
        cursor = datetime.combine(day, OPENING)
        final_start = datetime.combine(day, LAST_START)
        now_ar = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).replace(tzinfo=None)
        while cursor <= final_start:
            label = cursor.strftime("%H:%M")
            if label not in booked_times and cursor > now_ar:
                slots.append(label)
            cursor += timedelta(minutes=SLOT_MINUTES)
        return {"date": day.isoformat(), "slots": slots}
    finally:
        db.close()


@router.get("")
async def list_appointments(
    start: date = Query(...), end: date = Query(...),
    current_user: UserSchema = Depends(require_active_user),
):
    if current_user.role not in ("admin", "secretary", "company", "patient"):
        raise HTTPException(status_code=403, detail="No tenés permiso para ver el calendario")
    if end < start or (end - start).days > 62:
        raise HTTPException(status_code=422, detail="El período del calendario no es válido")
    clauses = ["a.start_at >= :start_at", "a.start_at < :end_at"]
    params = {"start_at": datetime.combine(start, time.min), "end_at": datetime.combine(end + timedelta(days=1), time.min)}
    db = _db()
    try:
        if current_user.role == "patient":
            clauses.append("p.user_id = :uid")
            params["uid"] = current_user.id
        elif current_user.role == "company":
            company_id = _company_id(db, current_user.id)
            if not company_id:
                return []
            clauses.append("p.company_id = :cid")
            params["cid"] = company_id
        rows = db.execute(text(f"""
            SELECT a.id, a.patient_id, a.start_at, a.end_at, a.status, a.created_at,
                   a.exam_type, a.payment_method, a.payment_amount, a.booking_phone, a.payment_status,
                   p.first_name, p.last_name, p.dni, p.phone, p.user_id, p.company_id,
                   u.email, c.name AS company_name
            FROM appointments a
            JOIN patients p ON p.id = a.patient_id
            LEFT JOIN users u ON u.id = p.user_id
            LEFT JOIN companies c ON c.id = p.company_id
            WHERE {' AND '.join(clauses)}
            ORDER BY a.start_at
        """), params).mappings().all()
        result = [_format(row) for row in rows]
        if not payment_config(db)["show_prices"]:
            for appointment in result:
                appointment["payment_amount"] = None
        return result
    finally:
        db.close()


@router.post("")
async def create_appointment(payload: AppointmentCreate, current_user: UserSchema = Depends(require_active_user)):
    if current_user.role not in ("admin", "secretary", "company", "patient"):
        raise HTTPException(status_code=403, detail="No tenés permiso para reservar turnos")
    if bool(payload.patient_id) == bool(payload.new_patient):
        raise HTTPException(status_code=422, detail="Seleccioná un paciente registrado o ingresá los datos del paciente nuevo")
    if payload.new_patient and current_user.role not in ("admin", "secretary"):
        raise HTTPException(status_code=403, detail="Solo administración y secretaría pueden registrar un paciente nuevo desde el calendario")
    start_at = _slot_start(payload.date, payload.time, payload.exam_type)
    amount = None
    phone = (payload.phone or (payload.new_patient.phone if payload.new_patient else "") or "").strip()
    if payload.exam_type in PAYMENT_EXAMS:
        if not phone:
            raise HTTPException(status_code=422, detail="El teléfono es obligatorio para este examen")
        if not payload.payment_method:
            raise HTTPException(status_code=422, detail="Seleccioná un medio de pago")
        settings_db = _db()
        try:
            config = payment_config(settings_db)
        finally:
            settings_db.close()
        if payload.payment_method == "transferencia" and not (config["alias"] and config["whatsapp"]):
            raise HTTPException(status_code=503, detail="Vitalis aún no configuró los datos de transferencia")
        if config["show_prices"]:
            if payload.payment_method not in config["prices"]:
                raise HTTPException(status_code=503, detail="Vitalis aún no configuró el precio")
            amount = Decimal(config["prices"][payload.payment_method])
    end_at = start_at + timedelta(minutes=SLOT_MINUTES)
    db = _db()
    appointment_id = str(uuid.uuid4())
    try:
        if payload.new_patient:
            details = payload.new_patient
            patient_id = str(uuid.uuid4())
            duplicate = db.execute(text("SELECT id FROM patients WHERE dni = :dni LIMIT 1"), {"dni": details.dni}).first()
            if duplicate:
                raise HTTPException(status_code=409, detail="Ya existe un paciente con ese DNI. Buscalo en la lista de pacientes registrados.")
            db.execute(text("""
                INSERT INTO patients (
                    id, first_name, last_name, dni, date_of_birth, phone,
                    address, social_security, company_id, user_id, patient_status
                ) VALUES (
                    :id, :first_name, :last_name, :dni, :date_of_birth, :phone,
                    NULL, NULL, NULL, NULL, 'En proceso'
                )
            """), {
                "id": patient_id,
                "first_name": details.first_name.strip(),
                "last_name": details.last_name.strip(),
                "dni": details.dni.strip(),
                "date_of_birth": details.date_of_birth.isoformat(),
                "phone": details.phone.strip(),
            })
            patient = {"id": patient_id, "company_id": None}
        else:
            patient_id = payload.patient_id
            patient = db.execute(text("SELECT id, user_id, company_id FROM patients WHERE id = :pid FOR UPDATE"),
                                 {"pid": patient_id}).mappings().first()
            if not patient:
                raise HTTPException(status_code=404, detail="No se encontró el paciente seleccionado")
            if current_user.role == "patient" and patient["user_id"] != current_user.id:
                raise HTTPException(status_code=403, detail="Solo podés reservar para vos")
            if current_user.role == "company":
                company_id = _company_id(db, current_user.id)
                if not company_id or str(patient["company_id"]) != company_id:
                    raise HTTPException(status_code=403, detail="Solo podés reservar para empleados de tu empresa")
        db.execute(text("""
            INSERT INTO appointments (id, patient_id, created_by_user_id, company_id, start_at, end_at, active_slot, status,
                exam_type, payment_method, payment_amount, booking_phone, payment_status)
            VALUES (:id, :pid, :uid, :cid, :start_at, :end_at, :slot, 'booked',
                :exam_type, :payment_method, :amount, :phone, :payment_status)
        """), {"id": appointment_id, "pid": patient_id, "uid": current_user.id,
               "cid": patient["company_id"], "start_at": start_at, "end_at": end_at, "slot": start_at, "exam_type": payload.exam_type,
               "payment_method": payload.payment_method if payload.exam_type in PAYMENT_EXAMS else None, "amount": str(amount) if amount is not None else None, "phone": phone or None, "payment_status": "pending" if payload.exam_type in PAYMENT_EXAMS else "not_required"})
        db.commit()
        return {"id": appointment_id, "patient_id": patient_id, "start_at": start_at.isoformat(),
                "end_at": end_at.isoformat(), "status": "booked", "patient_created": bool(payload.new_patient)}
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Ese horario ya fue reservado. Elegí otro turno disponible.")
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="No se pudo guardar el turno")
    finally:
        db.close()


@router.delete("/{appointment_id}")
async def cancel_appointment(appointment_id: str, current_user: UserSchema = Depends(require_active_user)):
    if current_user.role not in ("admin", "secretary", "company", "patient"):
        raise HTTPException(status_code=403, detail="No tenés permiso para cancelar turnos")
    db = _db()
    try:
        row = db.execute(text("""
            SELECT a.id, a.status, p.user_id, p.company_id
            FROM appointments a JOIN patients p ON p.id = a.patient_id
            WHERE a.id = :id FOR UPDATE
        """), {"id": appointment_id}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="No se encontró el turno")
        allowed = current_user.role in ("admin", "secretary")
        if current_user.role == "patient":
            allowed = row["user_id"] == current_user.id
        elif current_user.role == "company":
            allowed = bool(row["company_id"] and str(row["company_id"]) == _company_id(db, current_user.id))
        if not allowed:
            raise HTTPException(status_code=403, detail="No tenés permiso para cancelar este turno")
        if row["status"] == "cancelled":
            return {"id": appointment_id, "status": "cancelled"}
        db.execute(text("UPDATE appointments SET status = 'cancelled', active_slot = NULL WHERE id = :id"), {"id": appointment_id})
        db.commit()
        return {"id": appointment_id, "status": "cancelled"}
    except HTTPException:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{appointment_id}/confirm-payment")
async def confirm_payment(appointment_id: str, current_user: UserSchema = Depends(require_active_user)):
    if current_user.role not in ("admin", "secretary"):
        raise HTTPException(status_code=403, detail="Solo el personal de Vitalis puede confirmar pagos")
    db = _db()
    try:
        result = db.execute(text("""
            UPDATE appointments SET payment_status = 'paid'
            WHERE id = :id AND status = 'booked' AND payment_method IS NOT NULL
              AND payment_status = 'pending'
        """), {"id": appointment_id})
        if not result.rowcount:
            raise HTTPException(status_code=409, detail="El turno no tiene un pago pendiente")
        db.commit()
        return {"id": appointment_id, "payment_status": "paid"}
    except HTTPException:
        db.rollback()
        raise
    finally:
        db.close()

