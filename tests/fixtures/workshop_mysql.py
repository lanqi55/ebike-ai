"""第七周真实库预检与精准清理；只操作本轮已核对的工单子记录。"""

from tests.fixtures.mysql_work_orders import verify_owned


def preflight_workshop(lab):
    with lab.connection() as connection:
        with connection.cursor() as cursor:
            for table in ('measurement_record', 'diagnosis_record', 'diagnosis_review', 'diagnosis_measurement_evidence'):
                cursor.execute('SELECT COUNT(*) AS n FROM information_schema.TABLES '
                               'WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s AND ENGINE=%s', (table, 'InnoDB'))
                assert cursor.fetchone()['n'] == 1, '请先审阅并确认执行第七周 SQL；测试不会自动建表'


def cleanup_workshop(lab):
    """先验证原工单归属，再在同一事务清理其新表记录；不使用模糊前缀删除。"""
    with lab.connection() as connection:
        with connection.cursor() as cursor:
            for expected in lab.records['work_order']:
                cursor.execute('SELECT * FROM work_order WHERE work_order_no=%s FOR UPDATE', (expected['work_order_no'],))
                row = cursor.fetchone()
                if row is None:
                    continue
                assert 'reported_symptom' in expected
                verify_owned(row, expected)
                oid = row['id']
                cursor.execute('SELECT id FROM diagnosis_record WHERE work_order_id=%s', (oid,))
                ids = [record['id'] for record in cursor.fetchall()]
                for did in ids:
                    cursor.execute('DELETE FROM diagnosis_review WHERE reviewed_diagnosis_id=%s', (did,))
                    cursor.execute('DELETE FROM diagnosis_measurement_evidence WHERE diagnosis_id=%s', (did,))
                cursor.execute('DELETE FROM diagnosis_record WHERE work_order_id=%s', (oid,))
                cursor.execute('DELETE FROM measurement_record WHERE work_order_id=%s', (oid,))
        connection.commit()


def fake_runner(symptom, measurements):
    return '离线合成建议：请维修师复检。', {'mode': 'offline', 'measurements': measurements}
