-- Private psychophysical medical history data for Vitalis staff.
-- Run once before deploying the backend route.
CREATE TABLE IF NOT EXISTS medical_record_psychotechnical (
    id CHAR(36) NOT NULL,
    patient_id CHAR(36) NOT NULL,
    record_data JSON NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'draft',
    created_by_user_id CHAR(36) NOT NULL,
    updated_by_user_id CHAR(36) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_mr_psych_patient_created (patient_id, created_at),
    CONSTRAINT fk_mr_psych_patient
        FOREIGN KEY (patient_id) REFERENCES patients (id) ON DELETE CASCADE,
    CONSTRAINT fk_mr_psych_created_by
        FOREIGN KEY (created_by_user_id) REFERENCES users (id),
    CONSTRAINT fk_mr_psych_updated_by
        FOREIGN KEY (updated_by_user_id) REFERENCES users (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
