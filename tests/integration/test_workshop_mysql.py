"""显式真实 MySQL 测试；沿用已有隔离练习库，不自动建表或调用模型。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest

from ebike_ai.repositories.workshop import WorkshopRepository
from ebike_ai.services.work_order import WorkOrderService
from ebike_ai.services.workshop import WorkshopError, WorkshopService
from tests.fixtures.workshop_mysql import cleanup_workshop, fake_runner, preflight_workshop


pytestmark = [pytest.mark.integration, pytest.mark.db]


@pytest.fixture
def workshop_lab(work_order_lab):
    preflight_workshop(work_order_lab)
    try:
        yield work_order_lab
    finally:
        cleanup_workshop(work_order_lab)


def prepare_order(lab, index=0):
    oid = WorkOrderService(lab.connect).create_work_order(**lab.order(index=index))
    lab.remember_order_id(oid, index=index)
    return oid


def test_mysql_commit_replay_cross_order_and_review(workshop_lab):
    lab = workshop_lab
    first, second = prepare_order(lab), prepare_order(lab, 1)
    service = WorkshopService(lab.connect, fake_runner, model_name='fake-mysql-test')
    data = dict(request_id=str(uuid4()), target_label='测试测点', metric_code='VOLTAGE',
                measurement_value='0', unit_code='V', source_type='SIMULATOR')
    mid = service.add_measurement(first, data)['id']
    with pytest.raises(WorkshopError) as error:
        service.diagnose(second, str(uuid4()), [mid])
    assert error.value.code == 'MEASUREMENT_MISMATCH'
    key = str(uuid4())
    original = service.diagnose(first, key, [mid])
    assert service.diagnose(first, key, [mid])['id'] == original['id']
    review = service.review(first, original['id'], {
        'decision': 'CORRECTED', 'review_note': '合成测试', 'replacement_text': '人工合成结论'})
    rows = service.diagnoses(first)
    assert len(rows) == 2 and rows[0]['id'] == review['replacement_diagnosis_id']
    assert rows[1]['conclusion_text'] == original['conclusion_text']


def test_mysql_correction_and_review_roll_back_together(workshop_lab):
    lab = workshop_lab
    oid = prepare_order(lab)
    service = WorkshopService(lab.connect, fake_runner)
    original = service.diagnose(oid, str(uuid4()), [])
    class FailingRepository(WorkshopRepository):
        def add_review(self, *args):
            raise RuntimeError('合成写入故障')
    broken = WorkshopService(lab.connect, fake_runner, FailingRepository)
    with pytest.raises(WorkshopError):
        broken.review(oid, original['id'], {'decision': 'CORRECTED', 'review_note': '合成理由', 'replacement_text': '不能留下此记录'})
    assert len(service.diagnoses(oid)) == 1
    assert service.diagnoses(oid)[0]['review'] is None


def test_mysql_concurrent_reservation_invokes_model_once(workshop_lab):
    lab = workshop_lab
    oid = prepare_order(lab)
    entered, finish = Event(), Event()
    calls = []
    def runner(*args):
        calls.append(1)
        entered.set()
        assert finish.wait(10)
        return fake_runner(*args)
    service = WorkshopService(lab.connect, runner)
    key = str(uuid4())
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(service.diagnose, oid, key, [])
        assert entered.wait(10)
        try:
            with pytest.raises(WorkshopError) as error:
                service.diagnose(oid, key, [])
            assert error.value.code == 'DIAGNOSIS_RUNNING'
        finally:
            finish.set()
        assert future.result()['execution_status'] == 'SUCCEEDED'
    assert len(calls) == 1
