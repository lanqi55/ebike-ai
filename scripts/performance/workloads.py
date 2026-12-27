"""仅允许经过自检的本机离线演练服务；不调用真实模型或评测接口。"""

import json
import os
from pathlib import Path
from uuid import uuid4

from locust import HttpUser, constant, events, task
from locust.exception import StopUser
from scripts.performance.load import verify_offline_target


@events.init.add_listener
def verify_target(environment, **kwargs):
    host = environment.host or environment.parsed_options.host
    verify_offline_target(host)


class Workload(HttpUser):
    abstract = True
    wait_time = constant(0)

    def on_start(self):
        with self.client.post('/work-orders', json={
            'work_order_no': 'LOAD-' + uuid4().hex[:25], 'vehicle_id': 1,
            'reported_symptom': '合成压测现象', 'report_source': 'CUSTOMER_STATEMENT',
        }, name='准备工单', catch_response=True, timeout=10) as response:
            if response.status_code != 201:
                response.failure('准备工单失败')
                raise StopUser()
            self.order_id = response.json()['id']


class OrdersUser(Workload):
    @task
    def read_orders(self):
        self.client.get('/work-orders?limit=20&offset=0', name='工单列表', timeout=10)
        self.client.get(f'/work-orders/{self.order_id}', name='工单详情', timeout=10)


class DiagnosisUser(Workload):
    @task
    def diagnose(self):
        with self.client.post(f'/work-orders/{self.order_id}/diagnoses', json={
            'request_id': str(uuid4()), 'measurement_ids': [],
        }, name='工单诊断（假模型）', catch_response=True, timeout=30) as response:
            if response.status_code != 201:
                response.failure('诊断 HTTP 失败')
            elif response.json().get('execution_status') != 'SUCCEEDED':
                response.failure('诊断业务失败')


@events.quitting.add_listener
def save_summary(environment, **kwargs):
    def summary(entry):
        count = entry.num_requests
        return {'requests': count, 'failures': entry.num_failures,
                'error_rate': entry.num_failures / count if count else None,
                'rps': entry.total_rps, 'p95_ms': entry.get_response_time_percentile(.95) if count else None,
                'p99_ms': entry.get_response_time_percentile(.99) if count else None}
    path = os.environ.get('EBIKE_LOAD_SUMMARY')
    if not path:
        return
    result = {'total': summary(environment.stats.total), 'endpoints': {
        f'{method} {name}': summary(entry) for (name, method), entry in environment.stats.entries.items()},
        'limitation': '本机 SQLite 替身与假模型；包含升压及准备工单，不代表 MySQL 或真实模型容量'}
    Path(path).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
