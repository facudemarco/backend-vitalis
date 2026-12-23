from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text

from auth.authentication import require_roles
from Database.getConnection import getConnectionForLogin
from models.user import UserSchema

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def notify_employee_created(db, patient_id: str, company_id: str) -> None:
    """Create one persistent alert per active secretary within the caller's transaction."""
    db.execute(text("""
        INSERT INTO employee_notifications
            (id, recipient_user_id, patient_id, company_id, created_at)
        SELECT UUID(), id, :patient_id, :company_id, UTC_TIMESTAMP()
        FROM users
        WHERE role = 'secretary' AND is_active = 1
    """), {"patient_id": patient_id, "company_id": company_id})


@router.get("", response_model=dict)
def get_notifications(
    response: Response,
    current_user: UserSchema = Depends(require_roles("secretary")),
):
    """Return the newest notifications (unread first) and the complete unread count."""
    response.headers["Cache-Control"] = "no-store"
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")

    try:
        params = {"recipient": current_user.id}
        unread_count = db.execute(text("""
            SELECT COUNT(*) FROM employee_notifications
            WHERE recipient_user_id = :recipient AND read_at IS NULL
        """), params).scalar_one()

        rows = db.execute(text("""
            SELECT n.id, n.patient_id, n.created_at, n.read_at,
                   p.first_name, p.last_name, c.name AS company_name
            FROM employee_notifications n
            JOIN patients p ON p.id = n.patient_id
            JOIN companies c ON c.id = n.company_id
            WHERE n.recipient_user_id = :recipient
            ORDER BY (n.read_at IS NULL) DESC, n.created_at DESC, n.id DESC
            LIMIT 50
        """), params).mappings().all()

        return {
            "unread_count": unread_count,
            "notifications": [
                {
                    "id": row["id"],
                    "patient_id": row["patient_id"],
                    "employee_name": " ".join(
                        str(value).strip()
                        for value in (row["first_name"], row["last_name"])
                        if value and str(value).strip()
                    ),
                    "company_name": row["company_name"],
                    "created_at": str(row["created_at"]).replace(" ", "T") + "Z",
                    "read": row["read_at"] is not None,
                }
                for row in rows
            ],
        }
    finally:
        db.close()


@router.patch("/read-all", response_model=dict)
def mark_all_read(current_user: UserSchema = Depends(require_roles("secretary"))):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")

    try:
        db.execute(text("""
            UPDATE employee_notifications SET read_at = UTC_TIMESTAMP()
            WHERE recipient_user_id = :recipient AND read_at IS NULL
        """), {"recipient": current_user.id})
        db.commit()
        return {"detail": "Notifications marked as read"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.patch("/{notification_id}/read", response_model=dict)
def mark_notification_read(
    notification_id: str,
    current_user: UserSchema = Depends(require_roles("secretary")),
):
    db = getConnectionForLogin()
    if db is None:
        raise HTTPException(status_code=500, detail="Database connection error")

    try:
        params = {"id": notification_id, "recipient": current_user.id}
        row = db.execute(text("""
            SELECT id FROM employee_notifications
            WHERE id = :id AND recipient_user_id = :recipient
        """), params).first()

        if not row:
            raise HTTPException(status_code=404, detail="Notification not found")

        db.execute(text("""
            UPDATE employee_notifications SET read_at = UTC_TIMESTAMP()
            WHERE id = :id AND recipient_user_id = :recipient AND read_at IS NULL
        """), params)
        db.commit()
        return {"detail": "Notification marked as read"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
