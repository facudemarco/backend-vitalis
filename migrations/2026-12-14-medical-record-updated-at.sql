-- Ejecutar una sola vez en MariaDB antes de desplegar el backend.
-- Permite identificar y recuperar primero la historia clínica modificada más recientemente.
ALTER TABLE medical_record
    ADD COLUMN IF NOT EXISTS updated_at DATETIME(6)
    NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
    ON UPDATE CURRENT_TIMESTAMP(6);
