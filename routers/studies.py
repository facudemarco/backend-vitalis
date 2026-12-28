from os import name
from Database.getConnection import engine
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, status, Form, UploadFile, File, Query
from fastapi.responses import FileResponse
from models.user import User
from auth.authentication import require_active_user, require_roles
from Database.getConnection import getConnectionForLogin
from sqlalchemy import text
from datetime import datetime
import uuid
import os
from typing import Optional
import shutil
import mimetypes
from typing import List
from services.patient_access import require_patient_access

router = APIRouter(prefix="/studies")

STUDIES_DIR = os.getenv("STUDIES_DIR", "/home/iweb/vitalis/data/studies/")
if os.name != 'posix' and not os.getenv("STUDIES_DIR"):
     # Fallback for windows dev
     PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
     STUDIES_DIR = os.path.join(PROJECT_ROOT, "studies")
     
DOMAIN_URL = "https://saludvitalis.org/MdpuF8KsXiRArNlHtl6pXO2XyLSJMTQ8_Vitalis/api/studies/files/public"

STUDIES_ADMIN_DIR = os.getenv("STUDIES_ADMIN_DIR", "/home/iweb/vitalis/data/studies_admin/")
if os.name != 'posix' and not os.getenv("STUDIES_ADMIN_DIR"):
     # Fallback for windows dev
     PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
     STUDIES_ADMIN_DIR = os.path.join(PROJECT_ROOT, "studies_admin")
     
# Ensure studies admin directory exists
try:
    os.makedirs(STUDIES_ADMIN_DIR, exist_ok=True)
except Exception as e:
    print(f"Warning: Could not create studies admin directory: {e}")

DOMAIN_URL_ADMIN = "https://saludvitalis.org/MdpuF8KsXiRArNlHtl6pXO2XyLSJMTQ8_Vitalis/api/studies_admin/files"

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
    
    # Default for studies might be .pdf or .png depending on context, 
    # but let's keep it consistent or use a sensible default.
    return ext or ""

def _format_study(row) -> dict:
    return {
        "id": row["id"],
        "patient_id": row["patient_id"],
        # "professional_id": row["professional_id"], # Removed as column doesn't exist
        "created_by_user_id": row["created_by_user_id"],
        "study_type": row["study_type"],
        # "title": row["title"],
        # "description": row["description"],
        # "status": row["status"], # Removed as column doesn't exist
        "created_at": row.get("created_at"),
        "requires_report": bool(row.get("requires_report", True)),
    }

def _check_access_to_patient(current_user: User, patient_id: str, db):
    return require_patient_access(db, current_user, patient_id)

@router.post("/patient/{patient_id}", tags=["Studies"])
async def create_study(
    patient_id: str,
    study_type: str = Form(...),
    status: str = Form(...),
    study_files: Optional[List[UploadFile]] = File(None),
    current_user: User = Depends(require_roles("admin", "professional", "secretary"))
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")

    try:
        normalized_study_type = study_type.strip().casefold()
        consent_study = normalized_study_type == "consentimiento informado"
        height_questionnaire_study = normalized_study_type == "cuestionario para trabajadores en altura, conducción de vehículos y trabajos en espacios confinados"
        special_pdf_study = consent_study or height_questionnaire_study
        study_files = study_files or []

        consent_id_to_complete = None
        if special_pdf_study:
            if current_user.role not in ("admin", "professional"):
                raise HTTPException(
                    status_code=403,
                    detail="Solo administradores y profesionales pueden registrar este estudio"
                )
            if len(study_files) != 1:
                raise HTTPException(
                    status_code=422,
                    detail="Este estudio requiere exactamente un archivo PDF"
                )

            consent_file = study_files[0]
            if Path(consent_file.filename or "").suffix.lower() != ".pdf":
                raise HTTPException(
                    status_code=422,
                    detail="Este estudio debe adjuntarse en formato PDF"
                )

            pdf_header = await consent_file.read(5)
            if pdf_header != b"%PDF-":
                raise HTTPException(
                    status_code=422,
                    detail="El archivo seleccionado no parece ser un PDF válido"
                )
            await consent_file.seek(0)

            # Lock the patient row so concurrent requests cannot create duplicate consents.
            patient = db.execute(
                text("SELECT id FROM patients WHERE id = :patient_id FOR UPDATE"),
                {"patient_id": patient_id}
            ).mappings().first()
            if not patient:
                raise HTTPException(status_code=404, detail="Patient not found")

            existing_consents = db.execute(
                text("""
                    SELECT id
                    FROM studies
                    WHERE patient_id = :patient_id
                      AND LOWER(TRIM(study_type)) = :study_type
                    ORDER BY created_at ASC
                    FOR UPDATE
                """),
                {"patient_id": patient_id, "study_type": normalized_study_type}
            ).mappings().all()

            if len(existing_consents) > 1:
                raise HTTPException(
                    status_code=409,
                    detail="Este paciente tiene registros duplicados de este estudio. Eliminá los duplicados antes de adjuntar el PDF."
                )
            if existing_consents:
                existing_consent_id = existing_consents[0]["id"]
                existing_file = db.execute(
                    text("SELECT id FROM study_files WHERE study_id = :study_id LIMIT 1"),
                    {"study_id": existing_consent_id}
                ).mappings().first()
                if existing_file:
                    raise HTTPException(
                        status_code=409,
                        detail="Este paciente ya tiene este estudio con PDF registrado"
                    )
                # Complete a legacy consent row created before PDF upload was required.
                consent_id_to_complete = existing_consent_id

            status = "Disponible"
        elif not study_files:
            raise HTTPException(status_code=422, detail="Debe adjuntar el archivo del estudio")

        # Check professional's role
        if not special_pdf_study and current_user.role == "professional":
            prof_row = db.execute(
                text("SELECT rol FROM professionals WHERE user_id = :uid LIMIT 1"),
                {"uid": current_user.id}
            ).mappings().first()
            if not prof_row:
                raise HTTPException(status_code=403, detail="Professional record not found")
            
            rol = prof_row["rol"]
            if rol == "tecnico":
                status = "pending"
            elif rol == "licenciado":
                status = "Disponible"
            elif rol == "especialista":
                pass
            else:
                raise HTTPException(status_code=403, detail="Invalid professional role")

        # Categories configured without a mandatory report are immediately available.
        # The report requirement takes precedence over the professional's default pending status
        # and over the client-provided status so these studies never need a separate confirmation.
        category_requires_report = db.execute(
            text("""
                SELECT requires_report
                FROM studies_admin
                WHERE LOWER(TRIM(name)) = LOWER(TRIM(:study_type))
                   OR LOWER(TRIM(name)) = CONCAT(LOWER(TRIM(:study_type)), 's')
                   OR LOWER(TRIM(:study_type)) = CONCAT(LOWER(TRIM(name)), 's')
                   OR (
                       LOWER(TRIM(:study_type)) = 'analisis-clinico'
                       AND LOWER(TRIM(name)) = LOWER('Análisis clínicos de laboratorio')
                   )
                LIMIT 1
            """),
            {"study_type": study_type}
        ).scalar()

        if category_requires_report is not None and not bool(category_requires_report):
            status = "Disponible"

        study_id = str(consent_id_to_complete or uuid.uuid4())
        created_at = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')

        # Reuse an incomplete legacy consent instead of creating a second row.
        if not consent_id_to_complete:
            db.execute(
                text("""
                    INSERT INTO studies (id, patient_id, created_by_user_id, study_type, status, created_at)
                    VALUES (:id, :patient_id, :created_by_user_id, :study_type, :status, :created_at)
                """),
                {
                    "id": study_id,
                    "patient_id": patient_id,
                    "created_by_user_id": current_user.id,
                    "study_type": study_type,
                    "status": status,
                    "created_at": created_at
                }
            )
        else:
            db.execute(
                text("UPDATE studies SET status = :status WHERE id = :study_id"),
                {"status": status, "study_id": study_id}
            )

        uploaded_files_data = []

        # Process Files
        for file in (study_files or []):
            if not os.path.exists(STUDIES_DIR):
                os.makedirs(STUDIES_DIR, exist_ok=True)
            
            # Normalize filename and ensure uniqueness
            ext = ".pdf" if special_pdf_study else get_file_extension(file)
            fname = f"{uuid.uuid4()}{ext}"
            path = os.path.join(STUDIES_DIR, fname)
            
            # Save file
            content = await file.read()
            with open(path, "wb") as f:
                f.write(content)
                
            size_bytes = len(content)
            url_main = f"{DOMAIN_URL}/{fname}"
            file_id = str(uuid.uuid4())
            now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
            
            # Insert File Record
            db.execute(
                text("""
                    INSERT INTO study_files (id, study_id, file_path, original_filename, mime_type, size_bytes, uploaded_at, is_report)
                    VALUES (:id, :study_id, :file_path, :original_filename, :mime_type, :size_bytes, :uploaded_at, :is_report)
                """),
                {
                    "id": file_id,
                    "study_id": study_id,
                    "file_path": url_main,
                    "original_filename": file.filename,
                    "mime_type": "application/pdf" if special_pdf_study else file.content_type,
                    "size_bytes": size_bytes,
                    "uploaded_at": now,
                    "is_report": False
                }
            )
            
            uploaded_files_data.append({
                "id": file_id,
                "url": url_main,
                "filename": file.filename
            })

        db.commit()
        return {
            "message": "Study created successfully",
            "id": study_id,
            "files": uploaded_files_data
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error creating study: {str(e)}")
    finally:
        db.close()

@router.get("/patient/{patient_id}", tags=["Studies"])
def get_studies(patient_id: str, current_user: User = Depends(require_active_user)):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        _check_access_to_patient(current_user, patient_id, db)
        rows = db.execute(
            text("""
                SELECT
                    s.id, s.patient_id, s.created_by_user_id, s.study_type, s.status, s.created_at,
                    COALESCE((
                        SELECT sa.requires_report
                        FROM studies_admin sa
                        WHERE LOWER(TRIM(sa.name)) = LOWER(TRIM(s.study_type))
                           OR LOWER(TRIM(sa.name)) = CONCAT(LOWER(TRIM(s.study_type)), 's')
                           OR LOWER(TRIM(s.study_type)) = CONCAT(LOWER(TRIM(sa.name)), 's')
                           OR (
                               LOWER(TRIM(s.study_type)) = 'analisis-clinico'
                               AND LOWER(TRIM(sa.name)) = LOWER('Análisis clínicos de laboratorio')
                           )
                        LIMIT 1
                    ), 1) AS requires_report
                FROM studies s
                WHERE s.patient_id = :patient_id
                ORDER BY created_at DESC
            """),
            {"patient_id": patient_id}
        ).mappings().all()
        
        if not rows:
            return {"studies": [], "total": 0}

        # Studies files
        # Fetch files for all studies matching the patient_id (which is safer and cleaner than passing a list of IDs)
        files_rows = db.execute(
            text("""
                SELECT id, study_id, file_path, original_filename, mime_type, size_bytes, uploaded_at, is_report
                FROM study_files
                WHERE study_id IN (
                    SELECT id FROM studies WHERE patient_id = :patient_id
                )
            """),
            {"patient_id": patient_id}
        ).mappings().all() 
        
        # Group files by study_id
        files_by_study = {}
        for f in files_rows:
            sid = f["study_id"]
            if sid not in files_by_study:
                files_by_study[sid] = []
            files_by_study[sid].append(f)
        
        studies = []
        for row in rows:
            sid = row["id"]
            studies.append({
                "id": sid,
                "patient_id": row["patient_id"],
                "created_by_user_id": row["created_by_user_id"],
                "study_type": row["study_type"],
                "status": row["status"],
                "created_at": row["created_at"],
                "requires_report": bool(row["requires_report"]),
                "files": [
                    {**file, "is_report": bool(file["is_report"])}
                    for file in files_by_study.get(sid, [])
                ]
            })
        
        return {"studies": studies, "total": len(studies)}
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error fetching studies" + str(e))
    finally:
        db.close()

@router.get("/{study_id}", tags=["Studies"])
def get_study(study_id: str, current_user: User = Depends(require_active_user)):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        row = db.execute(
            text("""
                SELECT
                    s.id, s.patient_id, s.created_by_user_id, s.study_type, s.status, s.created_at,
                    COALESCE((
                        SELECT sa.requires_report
                        FROM studies_admin sa
                        WHERE LOWER(TRIM(sa.name)) = LOWER(TRIM(s.study_type))
                           OR LOWER(TRIM(sa.name)) = CONCAT(LOWER(TRIM(s.study_type)), 's')
                           OR LOWER(TRIM(s.study_type)) = CONCAT(LOWER(TRIM(sa.name)), 's')
                           OR (
                               LOWER(TRIM(s.study_type)) = 'analisis-clinico'
                               AND LOWER(TRIM(sa.name)) = LOWER('Análisis clínicos de laboratorio')
                           )
                        LIMIT 1
                    ), 1) AS requires_report
                FROM studies s
                WHERE s.id = :sid
            """),
            {"sid": study_id}
        ).mappings().first()
        
        if not row:
            raise HTTPException(status_code=404, detail="Study not found")
        
        _check_access_to_patient(current_user, row["patient_id"], db)
        
        study = _format_study(row)
        
        files = db.execute(
            text("""
                SELECT id, study_id, file_path, original_filename, mime_type, size_bytes, uploaded_at, is_report
                FROM study_files
                WHERE study_id = :sid
            """),
            {"sid": study_id}
        ).mappings().all()
        
        study["files"] = [
            {
                "id": f["id"],
                "filename": f["original_filename"],
                "mime_type": f["mime_type"],
                "size_bytes": f["size_bytes"],
                "uploaded_at": f["uploaded_at"],
                "is_report": bool(f["is_report"]),
            } for f in files
        ]
        
        return study
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error fetching study" + str(e))
    finally:
        db.close()

@router.get("/files/{study_id}", tags=["Studies"])
def get_study_file_link(
    study_id: str,
    current_user: User = Depends(require_active_user),
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")

    try:
        row = db.execute(
            text("""
                SELECT
                    s.patient_id,
                    sf.file_path,
                    sf.original_filename,
                    sf.mime_type
                FROM studies s
                INNER JOIN study_files sf ON s.id = sf.study_id
                WHERE s.id = :study_id
                ORDER BY sf.uploaded_at DESC
                LIMIT 1
            """),
            {"study_id": study_id},
        ).mappings().first()

        if not row:
            raise HTTPException(status_code=404, detail="Study not found")

        _check_access_to_patient(current_user, row["patient_id"], db)

        # ✅ permisos (si es paciente)
        if current_user.role == "patient":
            user_patient_id = db.execute(
                text("SELECT id FROM patients WHERE user_id = :uid LIMIT 1"),
                {"uid": current_user.id},
            ).scalar()

            if not user_patient_id or str(user_patient_id) != str(row["patient_id"]):
                raise HTTPException(status_code=403, detail="Access denied")

        if not row["file_path"]:
            raise HTTPException(status_code=404, detail="File link not found")

        return {
            "url": row["file_path"], 
            "original_filename": row["original_filename"],
            "mime_type": row["mime_type"],
        }

    finally:
        db.close()


@router.get("/files/public/{filename}", tags=["Studies"])
def download_study_file(filename: str, current_user: User = Depends(require_active_user)):
    """Keep existing file URLs while checking publication and ownership."""
    if Path(filename).name != filename or "\\" in filename:
        raise HTTPException(status_code=404, detail="File not found")
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    try:
        file = db.execute(
            text("""
                SELECT s.patient_id, sf.file_path, sf.original_filename, sf.mime_type
                FROM study_files sf JOIN studies s ON s.id = sf.study_id
                WHERE sf.file_path = :file_url
            """),
            {"file_url": f"{DOMAIN_URL}/{filename}"},
        ).mappings().first()
        if not file:
            raise HTTPException(status_code=404, detail="File not found")
        _check_access_to_patient(current_user, file["patient_id"], db)
        path = Path(STUDIES_DIR) / filename
        if not path.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(
            path, media_type=file["mime_type"] or "application/octet-stream",
            filename=file["original_filename"] or filename,
            content_disposition_type="inline",
            headers={"Cache-Control": "private, no-store"},
        )
    finally:
        db.close()


@router.patch("/{study_id}", tags=["Studies"])
async def update_study(
    study_id: str,
    study_type: str = Form(default=None),
    status: str = Form(default=None),
    current_user: User = Depends(require_roles("professional", "admin", "secretary"))
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        row = db.execute(
            text("SELECT created_by_user_id, study_type FROM studies WHERE id = :sid"),
            {"sid": study_id}
        ).mappings().first()
        
        if not row:
            raise HTTPException(status_code=404, detail="Study not found")
        
        professional_role = None
        if current_user.role == "professional" and status is not None:
            prof_row = db.execute(
                text("SELECT rol FROM professionals WHERE user_id = :uid LIMIT 1"),
                {"uid": current_user.id}
            ).mappings().first()
            if not prof_row:
                raise HTTPException(status_code=403, detail="Professional record not found")
            professional_role = prof_row["rol"]

        if status == "Disponible":
            effective_study_type = study_type or row["study_type"]
            requires_report = db.execute(
                text("""
                    SELECT requires_report
                    FROM studies_admin
                    WHERE LOWER(TRIM(name)) = LOWER(TRIM(:study_type))
                   OR LOWER(TRIM(name)) = CONCAT(LOWER(TRIM(:study_type)), 's')
                   OR LOWER(TRIM(:study_type)) = CONCAT(LOWER(TRIM(name)), 's')
                       OR (
                           LOWER(TRIM(:study_type)) = 'analisis-clinico'
                           AND LOWER(TRIM(name)) = LOWER('Análisis clínicos de laboratorio')
                       )
                    LIMIT 1
                """),
                {"study_type": effective_study_type}
            ).scalar()

            # Non-specialist professionals may confirm only categories that do not require a report.
            if current_user.role == "professional" and professional_role != "especialista":
                if requires_report is None or bool(requires_report):
                    raise HTTPException(status_code=403, detail="Solo especialistas pueden confirmar estudios que requieren informe")

            # Unmatched legacy types keep the existing required-report behavior.
            if requires_report is None or bool(requires_report):
                report_id = db.execute(
                    text("SELECT id FROM study_files WHERE study_id = :sid AND is_report = 1 LIMIT 1"),
                    {"sid": study_id}
                ).scalar()
                if not report_id:
                    raise HTTPException(
                        status_code=422,
                        detail="Esta categoría requiere adjuntar un informe antes de confirmar el estudio."
                    )

        updates = []
        params = {"sid": study_id}
        
        if study_type is not None:
            updates.append("study_type = :study_type")
            params["study_type"] = study_type
        if status is not None:
            updates.append("status = :status")
            params["status"] = status
        
        if not updates:
            raise HTTPException(status_code=400, detail="No fields to update")
        
        db.execute(
            text(f"UPDATE studies SET {', '.join(updates)} WHERE id = :sid"),
            params
        )
        db.commit()
        
        return {"detail": "Study updated successfully", "study_id": study_id}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail="Error updating study")
    finally:
        db.close()

@router.delete("/{study_id}", tags=["Studies"])
async def delete_study(
    study_id: str,
    current_user: User = Depends(require_roles("admin", "secretary"))
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        study = db.execute(
            text("SELECT id FROM studies WHERE id = :sid"),
            {"sid": study_id}
        ).mappings().first()
        
        if not study:
            raise HTTPException(status_code=404, detail="Study not found")
        
        files = db.execute(
            text("SELECT file_path FROM study_files WHERE study_id = :sid"),
            {"sid": study_id}
        ).mappings().all()
        
        for f in files:
            try:
                # Resolve local path from potential URL
                fname = os.path.basename(f["file_path"])
                local_path = os.path.join(STUDIES_DIR, fname)
                if os.path.exists(local_path):
                    os.remove(local_path)
            except Exception:
                pass
        
        db.execute(text("DELETE FROM study_files WHERE study_id = :sid"), {"sid": study_id})
        db.execute(text("DELETE FROM studies WHERE id = :sid"), {"sid": study_id})
        db.commit()
        
        return {"detail": "Study deleted successfully", "study_id": study_id}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail="Error deleting study")
    finally:
        db.close()

@router.post("/{study_id}/files", tags=["Studies"])
async def upload_study_file(
    study_id: str,
    file: UploadFile = File(...),
    is_report: bool = Form(False),
    current_user: User = Depends(require_active_user)
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    file_path = None
    
    try:
        study = db.execute(
            text("SELECT id, patient_id, created_by_user_id FROM studies WHERE id = :sid"),
            {"sid": study_id}
        ).mappings().first()
        
        if not study:
            raise HTTPException(status_code=404, detail="Study not found")
        
        if current_user.role not in ("admin", "professional", "secretary"):
            raise HTTPException(status_code=403, detail="Only admin, secretary or professionals can upload files")
        
        os.makedirs(STUDIES_DIR, exist_ok=True)
        
        file_id = str(uuid.uuid4())
        file_extension = get_file_extension(file)
        stored_filename = f"{file_id}{file_extension}"
        file_path = os.path.join(STUDIES_DIR, stored_filename)
        
        with open(file_path, "wb") as f:
            content = await file.read()
            f.write(content)
        
        size_bytes = len(content)
        now = datetime.utcnow().isoformat()
        
        file_url = f"{DOMAIN_URL}/{stored_filename}"

        db.execute(text("""
            INSERT INTO study_files
            (id, study_id, file_path, original_filename, mime_type, size_bytes, uploaded_at, is_report)
            VALUES (:id, :study_id, :file_path, :original_filename, :mime_type, :size_bytes, :uploaded_at, :is_report)
        """), {
            "id": file_id,
            "study_id": study_id,
            "file_path": file_url,
            "original_filename": file.filename,
            "mime_type": file.content_type,
            "size_bytes": size_bytes,
            "uploaded_at": now,
            "is_report": is_report,
        })
        
        db.commit()
        
        return {
            "detail": "File uploaded successfully",
            "file_id": file_id,
            "filename": file.filename,
            "size_bytes": size_bytes,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        try:
            if file_path and os.path.exists(file_path):
                os.remove(file_path)
        except:
            pass
        raise HTTPException(status_code=500, detail="Error uploading file")
    finally:
        db.close()

@router.delete("/{study_id}/files/{file_id}", tags=["Studies"])
async def delete_study_file(
    study_id: str,
    file_id: str,
    current_user: User = Depends(require_roles("admin", "secretary"))
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        file_row = db.execute(
            text("SELECT file_path FROM study_files WHERE id = :fid AND study_id = :sid"),
            {"fid": file_id, "sid": study_id}
        ).mappings().first()
        
        if not file_row:
            raise HTTPException(status_code=404, detail="File not found")
        
        try:
            # Resolve local path from potential URL
            fname = os.path.basename(file_row["file_path"])
            local_path = os.path.join(STUDIES_DIR, fname)
            if os.path.exists(local_path):
                os.remove(local_path)
        except Exception:
            pass
        
        db.execute(
            text("DELETE FROM study_files WHERE id = :fid"),
            {"fid": file_id}
        )
        db.commit()
        
        return {"detail": "File deleted successfully", "file_id": file_id}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail="Error deleting file")
    finally:
        db.close()

# Studies admin

@router.post("/admin/create_study_category", tags=["Studies Admin"])
async def create_study_category(
    name: str = Form(...),
    requires_report: bool = Form(True),
    image: UploadFile = File(None),
    current_user: User = Depends(require_roles("admin", "secretary")),
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        id = str(uuid.uuid4())
        
        if image:
            file_id = str(uuid.uuid4())
            file_extension = get_file_extension(image)
            stored_filename = f"{file_id}{file_extension}"
            file_path = os.path.join(STUDIES_ADMIN_DIR, stored_filename)
            
            with open(file_path, "wb") as f:
                content = await image.read()
                f.write(content)
            
            # Construct URL
            base_url = DOMAIN_URL_ADMIN.rstrip("/")
            url_image = f"{base_url}/{stored_filename}"
            
            db.execute(
                text("INSERT INTO studies_admin (id, name, url_image, requires_report) VALUES (:id, :name, :url_image, :requires_report)"),
                {
                    "id": id,
                    "name": name,
                    "url_image": url_image,
                    "requires_report": requires_report
                }
            )
        
        db.commit()
        
        return {"detail": "Study created successfully", "study_id": id}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error creating study: {str(e)}")
    finally:
        db.close()
        
@router.get("/admin/get_study_categories", tags=["Studies Admin"])
def get_study_categories():
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        result = db.execute(
            text("SELECT id, name, url_image, requires_report FROM studies_admin")
        ).mappings().all()
        
        return {
            "studies_categories": [
                {**dict(row), "requires_report": bool(row["requires_report"])}
                for row in result
            ]
        }
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error getting study categories: {str(e)}")
    finally:
        db.close()

@router.put("/admin/update_study_category/{study_id}", tags=["Studies Admin"])
async def update_study_category(
    study_id: str,
    name: str = Form(...),
    requires_report: bool = Form(True),
    image: UploadFile = File(None),
    current_user: User = Depends(require_roles("admin", "secretary")),
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        if image:
            # 1. Get current image URL
            current_study = db.execute(
                text("SELECT url_image FROM studies_admin WHERE id = :id"),
                {"id": study_id}
            ).mappings().first()
            
            if current_study and current_study["url_image"]:
                try:
                    # Parse filename from URL
                    old_filename = current_study["url_image"].split("/")[-1]
                    old_file_path = os.path.join(STUDIES_ADMIN_DIR, old_filename)
                    if os.path.exists(old_file_path):
                        os.remove(old_file_path)
                except Exception as e:
                    print(f"Error removing old study image: {e}")

            # 2. Save new image
            file_id = str(uuid.uuid4())
            file_extension = get_file_extension(image)
            stored_filename = f"{file_id}{file_extension}"
            file_path = os.path.join(STUDIES_ADMIN_DIR, stored_filename)
            
            with open(file_path, "wb") as f:
                content = await image.read()
                f.write(content)
            
            # Construct URL
            base_url = DOMAIN_URL_ADMIN.rstrip("/")
            url_image = f"{base_url}/{stored_filename}"
            
            db.execute(
                text("UPDATE studies_admin SET name = :name, url_image = :url_image, requires_report = :requires_report WHERE id = :id"),
                {
                    "id": study_id,
                    "name": name,
                    "url_image": url_image,
                    "requires_report": requires_report
                }
            )
        else:
            # Only update name if no image provided
            db.execute(
                text("UPDATE studies_admin SET name = :name, requires_report = :requires_report WHERE id = :id"),
                {"id": study_id, "name": name, "requires_report": requires_report}
            )
        
        db.commit()
        
        return {"detail": "Study updated successfully", "study_id": study_id}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error updating study: {str(e)}")
    finally:
        db.close()

@router.delete("/admin/delete_study_category/{study_id}", tags=["Studies Admin"])
async def delete_study_category(
    study_id: str,
    current_user: User = Depends(require_roles("admin"))
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")
    
    try:
        # 1. Get study info to delete image
        current_study = db.execute(
            text("SELECT url_image FROM studies_admin WHERE id = :id"),
            {"id": study_id}
        ).mappings().first()
        
        if current_study and current_study["url_image"]:
            try:
                # Parse filename from URL
                old_filename = current_study["url_image"].split("/")[-1]
                old_file_path = os.path.join(STUDIES_ADMIN_DIR, old_filename)
                if os.path.exists(old_file_path):
                    os.remove(old_file_path)
            except Exception as e:
                print(f"Error removing study image: {e}")
        
        # 2. Delete study from database
        db.execute(
            text("DELETE FROM studies_admin WHERE id = :id"),
            {"id": study_id}
        )
        db.commit()
        
        return {"detail": "Study deleted successfully", "study_id": study_id}
    
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error deleting study: {str(e)}")
    finally:
        db.close()
