from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form
from models.user import UserSchema
from models.medical_record import (
    MedicalRecordFullRequest, MedicalRecordFullResponse,
    MedicalRecordBucodentalExam, MedicalRecordCardiovascularExam, MedicalRecordClinicalExam,
    MedicalRecordData, MedicalRecordDataImg, MedicalRecordDerivations, MedicalRecordDigestiveExam,
    MedicalRecordEvaluationType, MedicalRecordFamilyHistory, MedicalRecordGenitourinarioExam,
    MedicalRecordHabits, MedicalRecordHeadExam, MedicalRecordImmunizations, MedicalRecordLaboralContacts,
    MedicalRecordLaboralExam, MedicalRecordLaboralHistory, MedicalRecordNeuroClinicalExam,
    MedicalRecordOftalmologicoExam, MedicalRecordOrlExam, MedicalRecordOsteoarticularExam,
    MedicalRecordPersonalHistory, MedicalRecordPreviousProblems, MedicalRecordPsychiatricClinicalExam,
    MedicalRecordRecomendations, MedicalRecordRespiratorioExam, MedicalRecordSignatures,
    MedicalRecordSkinExam, MedicalRecordStudies, MedicalRecordSurgerys, MedicalRecordLaboralSignatures, MedicalRecordCuestionarioRiesgos, MedicalRecordDdjj, MedicalRecordNeuroMedicalExam, MedicalRecordOphthalmology
)
from auth.authentication import require_active_user, require_roles
from Database.getConnection import getConnectionForLogin
from sqlalchemy import text
from services.patient_access import require_patient_access
from services.medical_record_validation import validate_section_data, preflight_medical_record, database_save_error
from services.medical_record_persistence import reject_unknown_fields, verify_persisted
from services.medical_record_sections import existing_section_ids, read_patient_records
from datetime import datetime
from typing import List, Optional, Annotated, Any, Dict
from pydantic import Json, ValidationError, BeforeValidator
import json
import logging
import uuid
import os
import shutil
import mimetypes
from pathlib import Path
import json
from datetime import date

router = APIRouter(prefix="/medical-records", tags=["Medical Records"])

# Configuration for Signatures
SIGNATURES_DIR_ENV = os.getenv("SIGNATURES_DIR")
if SIGNATURES_DIR_ENV:
    SIGNATURES_DIR = Path(SIGNATURES_DIR_ENV)
elif os.name == 'posix':
    SIGNATURES_DIR = Path("/home/iweb/vitalis/data/signatures/")
else:
    # Default relative to this file: ./../../signatures
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    SIGNATURES_DIR = Path(os.path.join(BASE_DIR, "signatures"))

DOMAIN_URL = "https://saludvitalis.org/MdpuF8KsXiRArNlHtl6pXO2XyLSJMTQ8_Vitalis/api/signatures"

# Ensure signatures directory exists
try:
    os.makedirs(SIGNATURES_DIR, exist_ok=True)
except Exception as e:
    print(f"Warning: Could not create signatures directory: {e}")

# Configuration for Data Images
DATA_IMAGES_DIR_ENV = os.getenv("DATA_IMAGES_DIR")
if DATA_IMAGES_DIR_ENV:
    DATA_IMAGES_DIR = Path(DATA_IMAGES_DIR_ENV)
else:
    # Default relative to this file: ./../../data_images
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_IMAGES_DIR = Path(os.path.join(BASE_DIR, "data_images"))

# Ensure data images directory exists
try:
    os.makedirs(DATA_IMAGES_DIR, exist_ok=True)
except Exception as e:
    print(f"Warning: Could not create data images directory: {e}")

DATA_IMAGES_DOMAIN_URL = "https://saludvitalis.org/MdpuF8KsXiRArNlHtl6pXO2XyLSJMTQ8_Vitalis/api/data_images"


def clean_data(data: Any) -> Any:
    """
    Recorre recursivamente los datos y convierte cadenas vacías en None.
    """
    if isinstance(data, dict):
        return {k: clean_data(v) for k, v in data.items()}
    if isinstance(data, list):
        return [clean_data(i) for i in data]
    
    # Lista de valores que consideramos como "sin valor real"
    if data == "":
        return None
    return data


def _validate_required_columns(db, table_name: str, data_dict: dict) -> None:
    # Los campos clínicos son opcionales; validar que el esquema y los valores sean compatibles,
    # pero no exigir que cada columna NOT NULL del esquema se complete en el formulario.
    validate_section_data(db, table_name, data_dict, check_required=False)


def _get_professional_id(db, user_id: str) -> Optional[str]:
    row = db.execute(
        text("SELECT id FROM professionals WHERE user_id = :uid LIMIT 1"),
        {"uid": user_id}
    ).mappings().first()
    if not row:
        # If user is admin (which is allowed in create), they might not have a professional ID.
        # But for signatures we typically need one. We'll handle this in the route.
        return None
    return row["id"]

def get_file_extension(file: UploadFile) -> str:
    """
    Intenta obtener la extensión del archivo a partir de su nombre o su content_type.
    """
    # 1. Intentar por el nombre del archivo
    filename = file.filename or ""
    ext = os.path.splitext(filename)[1]
    
    # 2. Si no tiene extensión o es genérica, intentar por content_type
    if (not ext or ext.lower() not in ['.jpg', '.jpeg', '.png', '.webp', '.pdf']) and file.content_type:
        ext = mimetypes.guess_extension(file.content_type)
        if ext == ".jpe":
            ext = ".jpg"
    
    return ext or ".png"

def delete_physical_file(file_url: str, base_directory: Path):
    """
    Extrae el nombre del archivo de la URL y lo elimina del sistema de archivos.
    """
    if not file_url:
        return

    try:
        # Asumimos que la URL termina en /nombre_archivo.ext
        filename = file_url.split("/")[-1]
        file_path = base_directory / filename
        
        if file_path.exists():
            os.remove(file_path)
            print(f"File deleted: {file_path}")
        else:
            print(f"File not found on disk: {file_path}")
    except Exception as e:
        print(f"Error deleting file {file_url}: {e}")

@router.post("/", response_model=dict)
async def create_medical_record(
    patient_id: str = Form(...),
    data: str = Form(...),
    data_img: UploadFile = File(None),
    firma_medico_evaluador: UploadFile = File(None),
    fecha_medico_evaluador: Optional[date] = Form(None),
    firma_paciente: UploadFile = File(None),
    fecha_paciente: Optional[date] = Form(None),
    firma_medico_laboral: UploadFile = File(None),
    fecha_medico_laboral: Optional[date] = Form(None),
    firma_responsable: UploadFile = File(None),
    fecha_responsable: Optional[date] = Form(None),
    editor_user_id: Optional[str] = Form(None),
    current_user: UserSchema = Depends(require_roles("professional", "admin", "secretary"))
):
    """
    Create a complete medical record.
    - **patient_id**: The ID of the patient.
    - **data**: A JSON string matching `MedicalRecordFullRequest`.
    - **data_img**: Optional image for medical record data.
    - **file**: Optional signature image file.
    """
    if editor_user_id and editor_user_id != str(current_user.id):
        raise HTTPException(status_code=409, detail="La sesión cambió de cuenta. Volvé a ingresar con la cuenta original de la ficha.")
    try:
        request_model = MedicalRecordFullRequest.model_validate_json(data)
        reject_unknown_fields(json.loads(data), request_model)
    except ValidationError as exc:
        fields = [{"field": ".".join(str(part) for part in error["loc"]), "message": error["msg"]}
                  for error in exc.errors(include_input=False, include_url=False, include_context=False)]
        raise HTTPException(status_code=422, detail={"message": "Revisá los datos de la ficha.", "fields": fields})
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
        
    try:
        # 2. Check Patient
        patient = db.execute(
            text("SELECT id, company_id FROM patients WHERE id = :pid"),
            {"pid": patient_id}
        ).mappings().first()
        
        if not patient:
            raise HTTPException(status_code=404, detail="Patient not found")

        preflight_medical_record(db, request_model.model_dump(exclude_unset=True))

        # 3. Handle Signature File if present
        signature_url = None
        if firma_medico_evaluador:
            try:
                # Generate unique filename
                file_ext = get_file_extension(firma_medico_evaluador)
                filename = f"sig_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_medico_evaluador.file, buffer)
                
                # Construct URL
                # If DOMAIN_URL ends with /, don't add another.
                base_url = DOMAIN_URL.rstrip("/")
                signature_url = f"{base_url}/{filename}"
            except Exception as e:
                print(f"Error saving signature: {e}")
                # Continue without signature or fail? 
                # User requirement said "pide una imagen para luego guardarla". 
                # If it fails, maybe we should fail.
                raise HTTPException(status_code=500, detail=f"Error saving signature file: {str(e)}")

        # 3a. Handle Laboral Signature File if present
        laboral_signature_url = None
        if firma_medico_laboral:
            try:
                # Generate unique filename
                file_ext = get_file_extension(firma_medico_laboral)
                filename = f"sig_lab_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_medico_laboral.file, buffer)
                
                # Construct URL
                base_url = DOMAIN_URL.rstrip("/")
                laboral_signature_url = f"{base_url}/{filename}"
            except Exception as e:
                print(f"Error saving laboral signature: {e}")
                raise HTTPException(status_code=500, detail=f"Error saving laboral signature file: {str(e)}")

        # 3b. Handle Data Image File if present
        data_img_url = None
        if data_img:
            try:
                # Generate unique filename
                file_ext = get_file_extension(data_img)
                filename = f"data_{uuid.uuid4()}{file_ext}"
                file_path = DATA_IMAGES_DIR / filename 
                
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(data_img.file, buffer)
                
                # Construct URL
                base_url = DATA_IMAGES_DOMAIN_URL.rstrip("/")
                data_img_url = f"{base_url}/{filename}"
            except Exception as e:
                print(f"Error saving data image: {e}")
                raise HTTPException(status_code=500, detail=f"Error saving data image file: {str(e)}")

        # 3c. Handle Patient Signature File if present
        patient_signature_url = None
        if firma_paciente:
            try:
                # Generate unique filename
                file_ext = get_file_extension(firma_paciente)
                filename = f"sig_pat_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_paciente.file, buffer)
                
                # Construct URL
                base_url = DOMAIN_URL.rstrip("/")
                patient_signature_url = f"{base_url}/{filename}"
            except Exception as e:
                print(f"Error saving patient signature: {e}")
                raise HTTPException(status_code=500, detail=f"Error saving patient signature file: {str(e)}")
        
        # 3d. Handle Responsable Signature File if present
        responsable_signature_url = None
        if firma_responsable:
            try:
                # Generate unique filename
                file_ext = get_file_extension(firma_responsable)
                filename = f"sig_resp_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_responsable.file, buffer)
                
                # Construct URL
                base_url = DOMAIN_URL.rstrip("/")
                responsable_signature_url = f"{base_url}/{filename}"
            except Exception as e:
                print(f"Error saving responsable signature: {e}")
                raise HTTPException(status_code=500, detail=f"Error saving responsable signature file: {str(e)}")

        # 4. Insert Main Record
        record_id = str(uuid.uuid4())
        
        # 'medical_record' table only has id and patient_id in new schema
        db.execute(text("""
            INSERT INTO medical_record (id, patient_id)
            VALUES (:id, :patient_id)
        """), {
            "id": record_id,
            "patient_id": patient_id
        })

        # 5. Insert Sub-tables
        # We iterate over the fields of the request_model
        model_dump = request_model.model_dump(exclude_unset=True)
        # Limpiar placeholders de Swagger ("string" -> None)
        model_dump = clean_data(model_dump)
        
        # Helper to insert generic sub-table
        def insert_sub_table(table_name: str, data_dict: dict, inject_medical_record_id: bool = True):
            if not data_dict:
                 return
            
            # Prepare data
            data_dict["id"] = str(uuid.uuid4())
            if inject_medical_record_id:
                data_dict["medical_record_id"] = record_id

            _validate_required_columns(db, table_name, data_dict)

            # Construct Query dynamically
            columns = list(data_dict.keys())
            values_placeholders = [f":{col}" for col in columns]
            
            query = f"""
                INSERT INTO {table_name} ({', '.join(columns)})
                VALUES ({', '.join(values_placeholders)})
            """
            
            db.execute(text(query), data_dict)

        # Iterate through all fields in the request model
        # The field names in Pydantic match the Table names exactly (e.g. medical_record_clinical_exam)
        mr_data_id = None
        
        # KEY: We must insert medical_record_data FIRST if it exists, to get its ID for medical_record_data_img
        if request_model.medical_record_data:
             data_dict = request_model.medical_record_data.model_dump(exclude_unset=True)
             if data_dict:
                 # Always generate a new ID for the new record data, ignoring client input to prevent collisions
                 mr_data_id = str(uuid.uuid4())
                 data_dict["id"] = mr_data_id
                 
                 data_dict["medical_record_id"] = record_id

                 _validate_required_columns(db, "medical_record_data", data_dict)

                 # Insert manual
                 cols = list(data_dict.keys())
                 vals = [f":{col}" for col in cols]
                 query = f"INSERT INTO medical_record_data ({', '.join(cols)}) VALUES ({', '.join(vals)})"
                 db.execute(text(query), data_dict)

                 # Insert Data Image if exists
                 if data_img_url:
                     img_data = {
                         "id": str(uuid.uuid4()),
                         "medical_record_data_id": mr_data_id,
                         "url": data_img_url
                     }
                     db.execute(
                         text("INSERT INTO medical_record_data_img (id, medical_record_data_id, url) VALUES (:id, :medical_record_data_id, :url)"),
                         img_data
                     )

        for field_name, field_value in model_dump.items():
            if field_name == "medical_record_signatures": 
                continue 
            
            if field_name == "medical_record_laboral_signatures":
                continue

            
            if field_name == "medical_record_data":
                continue # Already handled
                
            if field_name == "medical_record_data_img":
                # Handle dependency
                if field_value and mr_data_id:
                     field_value["medical_record_data_id"] = mr_data_id
                     # Remove medical_record_id if Pydantic added it (it shouldn't have it in model? check model)
                     # Model: MedicalRecordDataImg(id, medical_record_data_id, url)
                     # It does NOT have medical_record_id. Good.
                if field_value:
                     insert_sub_table(field_name, field_value, inject_medical_record_id=False)
                continue

            if field_value:
                 try:
                     insert_sub_table(field_name, field_value)
                 except Exception as e:
                     raise e

        # 6. Insert Signature
        # Logic: 
        # - If file provided -> Create new signature entry with URL.
        # - If JSON `medical_record_signatures` provided -> Use it? 
        # - Merge them?
        # The user said "menos la que dice medical_records_signature que no solo aparece en el JSON si no que pide una imagen".
        # This implies we should merge.
        
        sig_data = model_dump.get("medical_record_signatures", {}) or {}
        if signature_url:
            sig_data["url"] = signature_url
        
        if sig_data or signature_url: # Only insert if we have something
            sig_data["id"] = str(uuid.uuid4())
            sig_data["medical_record_id"] = record_id
            sig_data["created_at"] = fecha_medico_evaluador
            
            # Get professional ID
            prof_id = None
            if current_user.role == "professional":
                prof_id = _get_professional_id(db, current_user.id)
            if prof_id:
                sig_data["professional_id"] = prof_id
            
            # If professional_id was in JSON, it takes precedence? Or ours? 
            # I'll let the JSON override if present, otherwise use Auth.
            
            columns = list(sig_data.keys())
            values_placeholders = [f":{col}" for col in columns]
            query = f"""
                INSERT INTO medical_record_signatures ({', '.join(columns)})
                VALUES ({', '.join(values_placeholders)})
            """
            db.execute(text(query), sig_data)

        # 7. Insert Laboral Signature
        lab_sig_data = model_dump.get("medical_record_laboral_signatures", {}) or {}
        if laboral_signature_url:
             lab_sig_data["url"] = laboral_signature_url
        
        if lab_sig_data or laboral_signature_url:
            lab_sig_data["id"] = str(uuid.uuid4())
            lab_sig_data["medical_record_id"] = record_id
            lab_sig_data["created_at"] = fecha_medico_laboral # Use the laboral date
            
            # Get professional ID
            prof_id = None
            if current_user.role == "professional":
                prof_id = _get_professional_id(db, current_user.id)
            if prof_id:
                 lab_sig_data["professional_id"] = prof_id
            
            columns = list(lab_sig_data.keys())
            values_placeholders = [f":{col}" for col in columns]
            query = f"""
                INSERT INTO medical_record_laboral_signatures ({', '.join(columns)})
                VALUES ({', '.join(values_placeholders)})
            """
            db.execute(text(query), lab_sig_data)

        # 8. Insert Patient Signature
        pat_sig_data = model_dump.get("medical_record_patient_signatures", {}) or {}
        if patient_signature_url:
            pat_sig_data["url"] = patient_signature_url
        
        if pat_sig_data or patient_signature_url:
            pat_sig_data["id"] = str(uuid.uuid4())
            pat_sig_data["medical_record_id"] = record_id
            pat_sig_data["created_at"] = fecha_paciente # Use the patient date
            
            pat_sig_data["patient_id"] = patient_id
            
            columns = list(pat_sig_data.keys())
            values_placeholders = [f":{col}" for col in columns]
            query = f"""
                INSERT INTO medical_record_patient_signatures ({', '.join(columns)})
                VALUES ({', '.join(values_placeholders)})
            """
            db.execute(text(query), pat_sig_data)

        # 9. Insert Responsable Signature
        resp_sig_data = model_dump.get("medical_record_medical_responsable_signatures", {}) or {}
        if responsable_signature_url:
            resp_sig_data["url"] = responsable_signature_url
        
        if resp_sig_data or responsable_signature_url:
            resp_sig_data["id"] = str(uuid.uuid4())
            resp_sig_data["medical_record_id"] = record_id
            resp_sig_data["created_at"] = fecha_responsable # Use the responsable date
            
            # Get professional ID
            prof_id = None
            if current_user.role == "professional":
                prof_id = _get_professional_id(db, current_user.id)
            if prof_id:
                resp_sig_data["professional_id"] = prof_id
            
            columns = list(resp_sig_data.keys())
            values_placeholders = [f":{col}" for col in columns]
            query = f"""
                INSERT INTO medical_record_medical_responsable_signatures ({', '.join(columns)})
                VALUES ({', '.join(values_placeholders)})
            """
            db.execute(text(query), resp_sig_data)

        verify_persisted(db, record_id, clean_data(request_model.model_dump(exclude_unset=True)))
        db.commit()
        return {"id": record_id, "detail": "Medical record created successfully"}

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise database_save_error(e, "create")
    finally:
        db.close()


def _with_data_images(db, records):
    """Attach medical_record_data_img, which hangs from medical_record_data."""
    data_ids = {r["medical_record_data"]["id"]: r for r in records if r.get("medical_record_data")}
    if data_ids:
        columns = ", ".join(f":d{i}" for i in range(len(data_ids)))
        rows = db.execute(
            text(f"SELECT * FROM medical_record_data_img WHERE medical_record_data_id IN ({columns}) ORDER BY id"),
            {f"d{i}": data_id for i, data_id in enumerate(data_ids)},
        ).mappings().all()
        for row in rows:
            image = {**row, "id": str(row["id"])}
            data_ids[str(image["medical_record_data_id"])].setdefault("medical_record_data_img", image)
    return records


@router.get("/patient/{patient_id}", response_model=List[MedicalRecordFullResponse])
async def get_medical_records_by_patient(
    patient_id: str,
    current_user: UserSchema = Depends(require_active_user)
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
        
    try:

        require_patient_access(db, current_user, patient_id)
        table_names = [
            "medical_record_bucodental_exam", "medical_record_cardiovascular_exam", "medical_record_clinical_exam",
            "medical_record_data", "medical_record_data_img", "medical_record_derivations", "medical_record_digestive_exam",
            "medical_record_evaluation_type", "medical_record_family_history", "medical_record_genitourinario_exam",
            "medical_record_habits", "medical_record_head_exam", "medical_record_immunizations", "medical_record_laboral_contacts",
            "medical_record_laboral_exam", "medical_record_laboral_history", "medical_record_neuro_clinical_exam",
            "medical_record_oftalmologico_exam", "medical_record_orl_exam", "medical_record_osteoarticular_exam",
            "medical_record_personal_history", "medical_record_previous_problems", "medical_record_psychiatric_clinical_exam",
            "medical_record_recomendations", "medical_record_respiratorio_exam", "medical_record_signatures",
            "medical_record_skin_exam", "medical_record_studies", "medical_record_surgerys", "medical_record_laboral_signatures", "medical_record_cuestionario_riesgos", "medical_record_ddjj", "medical_record_neuro_medical_exam", "medical_record_oftalmologico_medical_exam", "medical_record_ophthalmology", "medical_record_patient_signatures", "medical_record_medical_responsable_signatures"
        ]
        
        section_tables = [table for table in table_names if table != "medical_record_data_img"]
        try:
            return _with_data_images(db, read_patient_records(db, patient_id, section_tables))
        except Exception as e:
            # Keep tolerating an unavailable section: read them one by one.
            logging.getLogger(__name__).warning("medical_record_joined_read_failed exception=%s", type(e).__name__)

        # Get all parent records
        records = db.execute(
            text("SELECT id, patient_id FROM medical_record WHERE patient_id = :pid ORDER BY updated_at DESC, id DESC"),
            {"pid": patient_id}
        ).mappings().all()
        response_list = []

        for rec in records:
            full_rec = dict(rec) # Start with id, patient_id
            
            # For each sub-table, fetch the row
            # For each sub-table, fetch the row

            
            for table in table_names:
                if table == "medical_record_data_img":
                    continue # handled with data
                
                # Ensure record_id is string
                rec_id_str = str(rec["id"])
                
                try:
                    row = db.execute(
                        text(f"SELECT * FROM {table} WHERE medical_record_id = :rid LIMIT 1"),
                        {"rid": rec_id_str}
                    ).mappings().first()
                    
                    if row:
                        row_dict = dict(row)
                        # Ensure ID is string
                        if "id" in row_dict:
                           row_dict["id"] = str(row_dict["id"])
                        full_rec[table] = row_dict
                except Exception as e:
                    logging.getLogger(__name__).warning("medical_record_read_failed table=%s exception=%s", table, type(e).__name__)
            
            # Handle medical_record_data_img
            if "medical_record_data" in full_rec and full_rec["medical_record_data"]:
                data_dict = full_rec["medical_record_data"]
                # Ensure existing data ID is string
                data_id = str(data_dict["id"])
                

                
                try:
                    img_row = db.execute(
                        text("SELECT * FROM medical_record_data_img WHERE medical_record_data_id = :did LIMIT 1"),
                        {"did": data_id}
                    ).mappings().first()
                    
                    if img_row:
                        img_dict = dict(img_row)
                        if "id" in img_dict:
                            img_dict["id"] = str(img_dict["id"])
                        full_rec["medical_record_data_img"] = img_dict
                except Exception as e:
                    logging.getLogger(__name__).warning("medical_record_image_read_failed exception=%s", type(e).__name__)
                    
            response_list.append(full_rec)
            
        return response_list

    finally:
        db.close()

@router.delete("/{record_id}")
async def delete_medical_record(
    record_id: str,
    current_user: UserSchema = Depends(require_roles("admin", "professional", "secretary"))
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
        
    try:
        # ---------------------------------------------------------
        # 1. Recuperar info de archivos ANTES de borrar la DB
        # ---------------------------------------------------------
        
        # A. Buscar firmas (Evaluador y Laboral)
        signatures = db.execute(
            text("SELECT url FROM medical_record_signatures WHERE medical_record_id = :rid"), 
            {"rid": record_id}
        ).mappings().all()
        
        laboral_signatures = db.execute(
            text("SELECT url FROM medical_record_laboral_signatures WHERE medical_record_id = :rid"), 
            {"rid": record_id}
        ).mappings().all()

        patient_signatures = db.execute(
            text("SELECT url FROM medical_record_patient_signatures WHERE medical_record_id = :rid"), 
            {"rid": record_id}
        ).mappings().all()

        responsable_signatures = db.execute(
            text("SELECT url FROM medical_record_medical_responsable_signatures WHERE medical_record_id = :rid"), 
            {"rid": record_id}
        ).mappings().all()

        # B. Buscar Data Images (Es mas complejo porque requiere join o subquery)
        # Primero buscamos los IDs de medical_record_data asociados a este record
        data_rows = db.execute(
            text("SELECT id FROM medical_record_data WHERE medical_record_id = :rid"), 
            {"rid": record_id}
        ).mappings().all()
        
        data_images_urls = []
        for dr in data_rows:
            imgs = db.execute(
                text("SELECT url FROM medical_record_data_img WHERE medical_record_data_id = :did"),
                {"did": dr["id"]}
            ).mappings().all()
            for img in imgs:
                data_images_urls.append(img["url"])

        # ---------------------------------------------------------
        # 2. Eliminar archivos Físicos (Usando el helper)
        # ---------------------------------------------------------
        for sig in signatures:
            delete_physical_file(sig["url"], SIGNATURES_DIR)
            
        for l_sig in laboral_signatures:
            delete_physical_file(l_sig["url"], SIGNATURES_DIR)
        
        for p_sig in patient_signatures:
            delete_physical_file(p_sig["url"], SIGNATURES_DIR)
        
        for r_sig in responsable_signatures:
            delete_physical_file(r_sig["url"], SIGNATURES_DIR)
            
        for img_url in data_images_urls:
            delete_physical_file(img_url, DATA_IMAGES_DIR)

        # ---------------------------------------------------------
        # 3. Borrado en Base de Datos (Cascada Manual)
        # ---------------------------------------------------------

        # A. Primero borrar medical_record_data_img (Nivel más profundo)
        # Usamos los data_rows que recuperamos arriba para ser eficientes
        for dr in data_rows: 
            db.execute(text("DELETE FROM medical_record_data_img WHERE medical_record_data_id = :did"), {"did": dr["id"]})
            
        # B. Borrar medical_record_data
        db.execute(text("DELETE FROM medical_record_data WHERE medical_record_id = :rid"), {"rid": record_id})
        
        # C. Borrar el resto de tablas hijas
        table_names = [
            "medical_record_bucodental_exam", "medical_record_cardiovascular_exam", "medical_record_clinical_exam",
            "medical_record_derivations", "medical_record_digestive_exam",
            "medical_record_evaluation_type", "medical_record_family_history", "medical_record_genitourinario_exam",
            "medical_record_habits", "medical_record_head_exam", "medical_record_immunizations", "medical_record_laboral_contacts",
            "medical_record_laboral_exam", "medical_record_laboral_history", "medical_record_neuro_clinical_exam",
            "medical_record_oftalmologico_exam", "medical_record_orl_exam", "medical_record_osteoarticular_exam",
            "medical_record_personal_history", "medical_record_previous_problems", "medical_record_psychiatric_clinical_exam",
            "medical_record_recomendations", "medical_record_respiratorio_exam", "medical_record_signatures",
            "medical_record_skin_exam", "medical_record_studies", "medical_record_surgerys", "medical_record_laboral_signatures",
            "medical_record_cuestionario_riesgos", "medical_record_ddjj", "medical_record_neuro_medical_exam", "medical_record_oftalmologico_medical_exam", "medical_record_patient_signatures", "medical_record_medical_responsable_signatures"
        ]
        
        for table in table_names:
            db.execute(text(f"DELETE FROM {table} WHERE medical_record_id = :rid"), {"rid": record_id})
            
        # D. Finalmente, borrar el registro padre
        db.execute(text("DELETE FROM medical_record WHERE id = :rid"), {"rid": record_id})
        
        db.commit()
        return {"detail": "Record and associated files deleted successfully"}
        
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()

@router.put("/{record_id}")
async def update_medical_record(
    record_id: str,
    patient_id: str = Form(...),
    data: str = Form(...),
    data_img: UploadFile = File(None), 
    firma_medico_evaluador: UploadFile = File(None),
    fecha_medico_evaluador: Optional[date] = Form(None),
    firma_medico_laboral: UploadFile = File(None),
    fecha_medico_laboral: Optional[date] = Form(None),
    firma_paciente: UploadFile = File(None),
    fecha_paciente: Optional[date] = Form(None),
    firma_responsable: UploadFile = File(None),
    fecha_responsable: Optional[date] = Form(None),
    editor_user_id: Optional[str] = Form(None),
    current_user: UserSchema = Depends(require_roles("professional", "admin", "secretary"))
):
    if editor_user_id and editor_user_id != str(current_user.id):
        raise HTTPException(status_code=409, detail="La sesión cambió de cuenta. Volvé a ingresar con la cuenta original de la ficha.")
    try:
        request_model = MedicalRecordFullRequest.model_validate_json(data)
        reject_unknown_fields(json.loads(data), request_model)
    except ValidationError as exc:
        fields = [{"field": ".".join(str(part) for part in error["loc"]), "message": error["msg"]}
                  for error in exc.errors(include_input=False, include_url=False, include_context=False)]
        raise HTTPException(status_code=422, detail={"message": "Revisá los datos de la ficha.", "fields": fields})
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
        
    try:
        # Check record logic (igual que tenias)
        curr = db.execute(text("SELECT id FROM medical_record WHERE id = :id"), {"id": record_id}).fetchone()
        if not curr:
            raise HTTPException(status_code=404, detail="Medical record not found")

        preflight_medical_record(db, request_model.model_dump(exclude_unset=True))

        # Update parent patient_id (igual que tenias)
        db.execute(text("UPDATE medical_record SET patient_id = :pid, updated_at = CURRENT_TIMESTAMP(6) WHERE id = :rid"), {"pid": patient_id, "rid": record_id})
        
        # -------------------------------------------------
        # Lógica de Sub-tablas (Tu loop original)
        # -------------------------------------------------
        model_dump = request_model.model_dump(exclude_unset=True)
        # Limpiar placeholders de Swagger ("string" -> None)
        model_dump = clean_data(model_dump)
        
        # Necesitamos capturar el ID de medical_record_data si existe o se crea
        # para poder asociar la imagen data_img
        mr_data_id = None 
        separate_sections = ["medical_record_signatures", "medical_record_laboral_signatures", "medical_record_patient_signatures", "medical_record_data_img"]
        existing_ids = existing_section_ids(db, record_id, [
            name for name, value in model_dump.items()
            if name not in separate_sections and (value or name == "medical_record_data")
        ])

        for field_name, field_value in model_dump.items():
            if field_name in separate_sections:
                continue 

            # Lógica especial para capturar el ID de medical_record_data
            if field_name == "medical_record_data":
                # Verificamos si existe
                if existing_ids[field_name] is not None:
                    mr_data_id = str(existing_ids[field_name])
                else:
                    # New ID if inserted
                    mr_data_id = str(uuid.uuid4())

            if field_value:
                 # Check existence
                 existing_id = existing_ids[field_name]

                 if existing_id is not None:
                     # UPDATE
                     validation_data = {
                         **field_value,
                         "id": existing_id,
                         "medical_record_id": record_id,
                     }
                     _validate_required_columns(db, field_name, validation_data)

                     # Remove 'id' and 'medical_record_id' from update dict to avoid modifying PK/FK
                     update_data = {k: v for k, v in field_value.items() if k not in ["id", "medical_record_id"]}
                     
                     if update_data:
                         set_clause = ", ".join([f"{k} = :{k}" for k in update_data.keys()])
                         update_data["rid"] = record_id
                         
                         try:
                             db.execute(text(f"UPDATE {field_name} SET {set_clause} WHERE medical_record_id = :rid"), update_data)
                         except Exception as e:
                             print(f"Error updating {field_name}: {type(e).__name__}")
                             raise e
                 else:
                     # INSERT
                     insert_data = field_value.copy()
                     insert_data["id"] = str(uuid.uuid4())
                     
                     # Check if we already have an ID for medical_record_data
                     if field_name == "medical_record_data" and mr_data_id:
                          insert_data["id"] = mr_data_id

                     insert_data["medical_record_id"] = record_id
                     _validate_required_columns(db, field_name, insert_data)
                     
                     cols = ", ".join(insert_data.keys())
                     vals = ", ".join([f":{k}" for k in insert_data.keys()])
                     
                     try:
                         db.execute(text(f"INSERT INTO {field_name} ({cols}) VALUES ({vals})"), insert_data)
                     except Exception as e:
                         print(f"Error inserting {field_name}: {type(e).__name__}")
                         raise e
        if not mr_data_id:
            existing_data_row = db.execute(text("SELECT id FROM medical_record_data WHERE medical_record_id = :rid"), {"rid": record_id}).mappings().first()
            if existing_data_row:
                mr_data_id = existing_data_row["id"]

        # -------------------------------------------------
        # 1. Update DATA IMAGE (Lo que faltaba)
        # -------------------------------------------------
        if data_img and mr_data_id:
            try:
                # A. Buscar imagen vieja
                existing_img = db.execute(
                    text("SELECT id, url FROM medical_record_data_img WHERE medical_record_data_id = :did"),
                    {"did": mr_data_id}
                ).mappings().first()

                # B. Borrar imagen vieja fisica y registro
                if existing_img:
                    delete_physical_file(existing_img["url"], DATA_IMAGES_DIR)
                    db.execute(text("DELETE FROM medical_record_data_img WHERE id = :id"), {"id": existing_img["id"]})

                # C. Guardar imagen nueva
                file_ext = get_file_extension(data_img)
                filename = f"data_{uuid.uuid4()}{file_ext}"
                file_path = DATA_IMAGES_DIR / filename
                
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(data_img.file, buffer)
                
                new_url = f"{DATA_IMAGES_DOMAIN_URL.rstrip('/')}/{filename}"

                # D. Insertar nuevo registro
                db.execute(
                    text("INSERT INTO medical_record_data_img (id, medical_record_data_id, url) VALUES (:id, :did, :url)"),
                    {"id": str(uuid.uuid4()), "did": mr_data_id, "url": new_url}
                )

            except Exception as e:
                print(f"Error updating data image: {e}")
                # No lanzamos error 500 para no romper todo el update, pero logueamos.

        # -------------------------------------------------
        # 2. Update FIRMA EVALUADOR (Refactorizado)
        # -------------------------------------------------
        if firma_medico_evaluador:
            try:
                # A. Buscar vieja
                existing_sig = db.execute(text("SELECT id, url FROM medical_record_signatures WHERE medical_record_id = :rid"), {"rid": record_id}).mappings().first()
                
                # B. Borrar vieja
                if existing_sig:
                    delete_physical_file(existing_sig["url"], SIGNATURES_DIR) # Usando Helper
                    db.execute(text("DELETE FROM medical_record_signatures WHERE id = :id"), {"id": existing_sig["id"]})

                # C. Guardar nueva
                file_ext = get_file_extension(firma_medico_evaluador)
                filename = f"sig_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_medico_evaluador.file, buffer)
                
                new_url = f"{DOMAIN_URL.rstrip('/')}/{filename}"
                prof_id = _get_professional_id(db, current_user.id)

                # D. Insertar
                sig_data = {
                    "id": str(uuid.uuid4()), "medical_record_id": record_id, "url": new_url,
                    "professional_id": prof_id,
                    "created_at": fecha_medico_evaluador if fecha_medico_evaluador else datetime.utcnow()
                }
                # ... Query de insert (igual que tenías) ...
                keys = list(sig_data.keys())
                vals = [f":{k}" for k in keys]
                db.execute(text(f"INSERT INTO medical_record_signatures ({', '.join(keys)}) VALUES ({', '.join(vals)})"), sig_data)

            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Error signature update: {e}")

        # -------------------------------------------------
        # 3. Update FIRMA LABORAL (Refactorizado)
        # -------------------------------------------------
        if firma_medico_laboral:
            try:
                # A. Buscar vieja
                existing_lab = db.execute(text("SELECT id, url FROM medical_record_laboral_signatures WHERE medical_record_id = :rid"), {"rid": record_id}).mappings().first()
                
                # B. Borrar vieja
                if existing_lab:
                    delete_physical_file(existing_lab["url"], SIGNATURES_DIR) # Usando Helper
                    db.execute(text("DELETE FROM medical_record_laboral_signatures WHERE id = :id"), {"id": existing_lab["id"]})

                # C. Guardar nueva
                file_ext = get_file_extension(firma_medico_laboral)
                filename = f"sig_lab_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_medico_laboral.file, buffer)

                new_url = f"{DOMAIN_URL.rstrip('/')}/{filename}"
                prof_id = _get_professional_id(db, current_user.id)

                # D. Insertar
                lab_data = {
                    "id": str(uuid.uuid4()), "medical_record_id": record_id, "url": new_url,
                    "professional_id": prof_id,
                    "created_at": fecha_medico_laboral if fecha_medico_laboral else datetime.utcnow()
                }
                # ... Query de insert ...
                keys = list(lab_data.keys())
                vals = [f":{k}" for k in keys]
                db.execute(text(f"INSERT INTO medical_record_laboral_signatures ({', '.join(keys)}) VALUES ({', '.join(vals)})"), lab_data)

            except Exception as e:
                 raise HTTPException(status_code=500, detail=f"Error laboral signature update: {e}")

        # -------------------------------------------------
        # 4. Update FIRMA PACIENTE (Refactorizado)
        # -------------------------------------------------
        if firma_paciente:
            try:
                # A. Buscar vieja
                existing_pat = db.execute(text("SELECT id, url FROM medical_record_patient_signatures WHERE medical_record_id = :rid"), {"rid": record_id}).mappings().first()
                
                # B. Borrar vieja
                if existing_pat:
                    delete_physical_file(existing_pat["url"], SIGNATURES_DIR) # Usando Helper
                    db.execute(text("DELETE FROM medical_record_patient_signatures WHERE id = :id"), {"id": existing_pat["id"]})

                # C. Guardar nueva
                file_ext = get_file_extension(firma_paciente)
                filename = f"sig_pat_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_paciente.file, buffer)

                new_url = f"{DOMAIN_URL.rstrip('/')}/{filename}"
                prof_id = _get_professional_id(db, current_user.id)

                # D. Insertar
                pat_data = {
                    "id": str(uuid.uuid4()), "medical_record_id": record_id, "url": new_url,
                    "patient_id": patient_id,
                    "created_at": fecha_paciente if fecha_paciente else datetime.utcnow()
                }
                # ... Query de insert ...
                keys = list(pat_data.keys())
                vals = [f":{k}" for k in keys]
                db.execute(text(f"INSERT INTO medical_record_patient_signatures ({', '.join(keys)}) VALUES ({', '.join(vals)})"), pat_data)

            except Exception as e:
                 raise HTTPException(status_code=500, detail=f"Error paciente signature update: {e}")

        # -------------------------------------------------
        # 5. Update FIRMA RESPONSABLE (Refactorizado)
        # -------------------------------------------------
        if firma_responsable:
            try:
                # A. Buscar vieja
                existing_resp = db.execute(text("SELECT id, url FROM medical_record_medical_responsable_signatures WHERE medical_record_id = :rid"), {"rid": record_id}).mappings().first()
                
                # B. Borrar vieja
                if existing_resp:
                    delete_physical_file(existing_resp["url"], SIGNATURES_DIR) # Usando Helper
                    db.execute(text("DELETE FROM medical_record_medical_responsable_signatures WHERE id = :id"), {"id": existing_resp["id"]})

                # C. Guardar nueva
                file_ext = get_file_extension(firma_responsable)
                filename = f"sig_resp_{uuid.uuid4()}{file_ext}"
                file_path = SIGNATURES_DIR / filename
                with open(file_path, "wb") as buffer:
                    shutil.copyfileobj(firma_responsable.file, buffer)

                new_url = f"{DOMAIN_URL.rstrip('/')}/{filename}"
                prof_id = _get_professional_id(db, current_user.id)

                # D. Insertar
                resp_data = {
                    "id": str(uuid.uuid4()), "medical_record_id": record_id, "url": new_url,
                    "professional_id": prof_id,
                    "created_at": fecha_responsable if fecha_responsable else datetime.utcnow()
                }
                # ... Query de insert ...
                keys = list(resp_data.keys())
                vals = [f":{k}" for k in keys]
                db.execute(text(f"INSERT INTO medical_record_medical_responsable_signatures ({', '.join(keys)}) VALUES ({', '.join(vals)})"), resp_data)

            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Error responsable signature update: {e}")

        verify_persisted(db, record_id, clean_data(request_model.model_dump(exclude_unset=True)))
        db.commit()
        return {"detail": "Updated successfully with file management"}

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise database_save_error(e, "update")

    finally:
        db.close()