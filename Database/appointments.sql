-- Calendar slots for psychotechnical examinations.
-- Run this once before deploying the appointments API.
CREATE TABLE IF NOT EXISTS appointments (
    id CHAR(36) NOT NULL,
    patient_id CHAR(36) NOT NULL,
    created_by_user_id CHAR(36) NOT NULL,
    company_id CHAR(36) NULL,
    start_at DATETIME NOT NULL,
    end_at DATETIME NOT NULL,
    active_slot DATETIME NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'booked',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_appointments_active_slot (active_slot),
    KEY idx_appointments_start_at (start_at),
    KEY idx_appointments_patient_start (patient_id, start_at),
    CONSTRAINT fk_appointments_patient
        FOREIGN KEY (patient_id) REFERENCES patients (id) ON DELETE CASCADE,
    CONSTRAINT fk_appointments_creator
        FOREIGN KEY (created_by_user_id) REFERENCES users (id),
    CONSTRAINT fk_appointments_company
        FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
