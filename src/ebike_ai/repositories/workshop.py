"""工单测量、诊断和审核的参数化 SQL；不自行提交事务。"""

import json


def json_value(value):
    """将驱动返回的 JSON 文本还原为结构。"""
    return json.loads(value) if isinstance(value, str) else value


class WorkshopRepository:
    def __init__(self, connection):
        self.connection = connection

    def rows(self, sql, values=()):
        with self.connection.cursor() as cursor:
            cursor.execute(sql, values)
            return list(cursor.fetchall())

    def one(self, sql, values=()):
        with self.connection.cursor() as cursor:
            cursor.execute(sql, values)
            return cursor.fetchone()

    def write(self, sql, values=()):
        with self.connection.cursor() as cursor:
            cursor.execute(sql, values)
            return cursor.lastrowid

    def order(self, order_id, *, lock=False):
        return self.one("SELECT id, vehicle_id, reported_symptom, status FROM work_order WHERE id=%s"
                        + (" FOR UPDATE" if lock else ""), (order_id,))

    def orders(self, limit, offset):
        return self.rows("SELECT id, work_order_no, vehicle_id, reported_symptom, status, created_at "
                         "FROM work_order ORDER BY id DESC LIMIT %s OFFSET %s", (limit, offset))

    def vehicles(self, limit, offset):
        return self.rows("SELECT id, vehicle_code, brand, model FROM vehicle ORDER BY id DESC LIMIT %s OFFSET %s",
                         (limit, offset))

    def measurements(self, order_id):
        return self.rows("SELECT * FROM measurement_record WHERE work_order_id=%s ORDER BY id", (order_id,))

    def measurement_request(self, order_id, request_id):
        return self.one("SELECT * FROM measurement_record WHERE work_order_id=%s AND request_id=%s",
                        (order_id, request_id))

    def add_measurement(self, order_id, data, digest):
        return self.write(
            "INSERT INTO measurement_record (work_order_id,request_id,payload_hash,target_label,metric_code,"
            "measurement_value,unit_code,condition_note,source_type,event_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (order_id, data['request_id'], digest, data['target_label'], data['metric_code'],
             data['measurement_value'], data['unit_code'], data.get('condition_note'), data['source_type'], data.get('event_at')),
        )

    def diagnosis_request(self, order_id, request_id):
        return self.one("SELECT * FROM diagnosis_record WHERE work_order_id=%s AND request_id=%s",
                        (order_id, request_id))

    def diagnosis(self, order_id, diagnosis_id, *, lock=False):
        return self.one("SELECT * FROM diagnosis_record WHERE work_order_id=%s AND id=%s"
                        + (" FOR UPDATE" if lock else ""), (order_id, diagnosis_id))

    def diagnoses(self, order_id):
        rows = self.rows("SELECT * FROM diagnosis_record WHERE work_order_id=%s ORDER BY id DESC", (order_id,))
        for row in rows:
            row['review'] = self.review(row['id'])
        return rows

    def add_diagnosis(self, order_id, request_id, digest, evidence, model_name, *, conclusion=None):
        technician = conclusion is not None
        return self.write(
            "INSERT INTO diagnosis_record (work_order_id,request_id,payload_hash,producer_type,conclusion_stage,"
            "conclusion_text,execution_status,model_name,prompt_version,evidence_json) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (order_id, request_id, digest, 'TECHNICIAN' if technician else 'AI', 'FINAL' if technician else 'SUGGESTION',
             conclusion if technician else '诊断尚未完成', 'SUCCEEDED' if technician else 'RUNNING',
             None if technician else model_name, None if technician else 'workshop-v1',
             json.dumps(evidence, ensure_ascii=False, allow_nan=False)),
        )

    def link_measurement(self, diagnosis_id, measurement_id):
        self.write("INSERT INTO diagnosis_measurement_evidence (diagnosis_id,measurement_record_id) VALUES (%s,%s)",
                   (diagnosis_id, measurement_id))

    def finish(self, diagnosis_id, answer, result, error_code):
        self.write("UPDATE diagnosis_record SET conclusion_text=%s,execution_status=%s,error_code=%s,result_json=%s "
                   "WHERE id=%s AND execution_status='RUNNING'",
                   (answer, 'FAILED' if error_code else 'SUCCEEDED', error_code,
                    json.dumps(result, ensure_ascii=False, allow_nan=False), diagnosis_id))

    def review(self, diagnosis_id):
        return self.one("SELECT * FROM diagnosis_review WHERE reviewed_diagnosis_id=%s", (diagnosis_id,))

    def add_review(self, diagnosis_id, data, digest, replacement_id):
        return self.write("INSERT INTO diagnosis_review (reviewed_diagnosis_id,decision,review_note,"
                          "replacement_diagnosis_id,payload_hash) VALUES (%s,%s,%s,%s,%s)",
                          (diagnosis_id, data['decision'], data.get('review_note'), replacement_id, digest))
