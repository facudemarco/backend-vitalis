-- Execute before deploying the employee notifications API.
-- Additive migration; existing employees do not generate notifications.
CREATE TABLE IF NOT EXISTS employee_notifications (
    id CHAR(36) NOT NULL,
    recipient_user_id CHAR(36) NOT NULL,
    patient_id CHAR(36) NOT NULL,
    company_id CHAR(36) NOT NULL,
    created_at DATETIME NOT NULL,
    read_at DATETIME NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_employee_notice_recipient_patient (recipient_user_id, patient_id),
    KEY idx_employee_notice_recipient_read_created (recipient_user_id, read_at, created_at),
    CONSTRAINT fk_employee_notice_recipient
        FOREIGN KEY (recipient_user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_employee_notice_patient
        FOREIGN KEY (patient_id) REFERENCES patients (id) ON DELETE CASCADE,
    CONSTRAINT fk_employee_notice_company
        FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
