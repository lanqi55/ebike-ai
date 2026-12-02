-- 先阅读 docs/week7-workshop.md 的执行与回退说明。
-- 在用户确认的练习库中逐句执行；不自动创建数据库，不覆盖已有表。
-- 需要已有 vehicle、battery、work_order。DDL 不能用 ROLLBACK 撤销。
SET SESSION time_zone = '+00:00';

CREATE TABLE measurement_record (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    work_order_id BIGINT UNSIGNED NOT NULL,
    request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    payload_hash CHAR(64) CHARACTER SET ascii NOT NULL,
    target_label VARCHAR(100) NOT NULL,
    metric_code VARCHAR(32) NOT NULL,
    measurement_value DECIMAL(18,6) NOT NULL,
    unit_code VARCHAR(20) NOT NULL,
    condition_note VARCHAR(500) NULL,
    source_type VARCHAR(32) NOT NULL,
    event_at DATETIME(6) NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT uq_measurement_request UNIQUE (work_order_id, request_id),
    CONSTRAINT fk_measurement_order FOREIGN KEY (work_order_id) REFERENCES work_order(id),
    CONSTRAINT ck_measurement_target CHECK (CHAR_LENGTH(TRIM(target_label)) > 0),
    CONSTRAINT ck_measurement_metric CHECK (metric_code IN ('VOLTAGE','CURRENT','RESISTANCE')),
    CONSTRAINT ck_measurement_unit CHECK (
        (metric_code = 'VOLTAGE' AND unit_code = 'V') OR
        (metric_code = 'CURRENT' AND unit_code = 'A') OR
        (metric_code = 'RESISTANCE' AND unit_code = 'OHM')),
    CONSTRAINT ck_measurement_source CHECK (source_type IN ('MANUAL_INSTRUMENT','ESP32','SIMULATOR','IMPORTED_RECORD','OTHER'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;

CREATE TABLE diagnosis_record (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    work_order_id BIGINT UNSIGNED NOT NULL,
    request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    payload_hash CHAR(64) CHARACTER SET ascii NOT NULL,
    producer_type VARCHAR(16) NOT NULL,
    conclusion_stage VARCHAR(16) NOT NULL,
    conclusion_text TEXT NOT NULL,
    execution_status VARCHAR(16) NOT NULL,
    error_code VARCHAR(64) NULL,
    model_name VARCHAR(100) NULL,
    prompt_version VARCHAR(100) NULL,
    evidence_json JSON NOT NULL,
    result_json JSON NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    CONSTRAINT uq_diagnosis_request UNIQUE (work_order_id, request_id),
    CONSTRAINT fk_diagnosis_order FOREIGN KEY (work_order_id) REFERENCES work_order(id),
    CONSTRAINT ck_diagnosis_producer CHECK (
        (producer_type = 'AI' AND conclusion_stage = 'SUGGESTION') OR
        (producer_type = 'TECHNICIAN' AND conclusion_stage = 'FINAL')),
    CONSTRAINT ck_diagnosis_status CHECK (execution_status IN ('RUNNING','SUCCEEDED','FAILED')),
    CONSTRAINT ck_diagnosis_error CHECK (
        (execution_status = 'FAILED' AND error_code IS NOT NULL) OR
        (execution_status <> 'FAILED' AND error_code IS NULL))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;

CREATE TABLE diagnosis_measurement_evidence (
    diagnosis_id BIGINT UNSIGNED NOT NULL,
    measurement_record_id BIGINT UNSIGNED NOT NULL,
    PRIMARY KEY (diagnosis_id, measurement_record_id),
    CONSTRAINT fk_evidence_diagnosis FOREIGN KEY (diagnosis_id) REFERENCES diagnosis_record(id),
    CONSTRAINT fk_evidence_measurement FOREIGN KEY (measurement_record_id) REFERENCES measurement_record(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;

CREATE TABLE diagnosis_review (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    reviewed_diagnosis_id BIGINT UNSIGNED NOT NULL,
    decision VARCHAR(16) NOT NULL,
    review_note VARCHAR(2000) NULL,
    replacement_diagnosis_id BIGINT UNSIGNED NULL,
    payload_hash CHAR(64) CHARACTER SET ascii NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    CONSTRAINT uq_review_diagnosis UNIQUE (reviewed_diagnosis_id),
    CONSTRAINT fk_review_original FOREIGN KEY (reviewed_diagnosis_id) REFERENCES diagnosis_record(id),
    CONSTRAINT fk_review_replacement FOREIGN KEY (replacement_diagnosis_id) REFERENCES diagnosis_record(id),
    CONSTRAINT ck_review_decision CHECK (decision IN ('ACCEPTED','CORRECTED','REJECTED')),
    CONSTRAINT ck_review_replacement CHECK (
        (decision = 'CORRECTED' AND replacement_diagnosis_id IS NOT NULL) OR
        (decision <> 'CORRECTED' AND replacement_diagnosis_id IS NULL)),
    CONSTRAINT ck_review_note CHECK (decision = 'ACCEPTED' OR
        (review_note IS NOT NULL AND CHAR_LENGTH(TRIM(review_note)) > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs;
