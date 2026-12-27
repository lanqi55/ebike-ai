"""使用真实 SQL Repository 和独立 SQLite 替身验证流程；不代替 MySQL 集成测试。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import MagicMock
from uuid import uuid4
import json

import pytest
from fastapi.testclient import TestClient

from ebike_ai.repositories.workshop import WorkshopRepository
from ebike_ai.services.work_order import WorkOrderService
from ebike_ai.services.workshop import WorkshopError, WorkshopService, measurement_tool
from scripts.demo.workshop import OfflineLab, create_app


pytestmark = pytest.mark.integration


@pytest.fixture
def lab(tmp_path):
    return OfflineLab(tmp_path / 'test.sqlite')


@pytest.fixture
def client(lab):
    with TestClient(create_app(lab, static=False)) as client:
        yield client


def order(lab, number=None):
    return WorkOrderService(lab.connect).create_work_order(number or str(uuid4())[:32], 1, '灯不亮', 'CUSTOMER_STATEMENT')


def test_persistent_lab_reopens_same_order(tmp_path):
    """新建工作台实例后，按原编号读回完整工单。"""
    path = tmp_path / 'lab.sqlite'
    first = OfflineLab(path, reuse=True)
    oid = order(first, 'DAY52-002')
    original = WorkOrderService(first.connect).get_by_number('DAY52-002')
    assert original['id'] == oid

    reopened = OfflineLab(path, reuse=True)
    assert WorkOrderService(reopened.connect).get_by_number('DAY52-002') == original
    assert reopened.active_connections == 0


def test_default_lab_rejects_existing_demo(tmp_path):
    """普通演练不得复用持久化数据库。"""
    path = tmp_path / 'lab.sqlite'
    OfflineLab(path, reuse=True)
    with pytest.raises(ValueError, match='不存在的新路径'):
        OfflineLab(path)


def test_persistent_lab_rejects_unmarked_database(tmp_path):
    """即使表结构相同，也不能接管没有演示标识的数据库。"""
    path = tmp_path / 'lab.sqlite'
    OfflineLab(path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match='拒绝复用'):
        OfflineLab(path, reuse=True)
    assert path.read_bytes() == before


def measurement(**changes):
    return dict(request_id=str(uuid4()), target_label='转换器输出', metric_code='VOLTAGE',
                measurement_value='12.0', unit_code='V', source_type='SIMULATOR', **changes)


def add(client, oid, **changes):
    data = measurement()
    data.update(changes)
    response = client.post(f'/work-orders/{oid}/measurements', json=data)
    assert response.status_code == 201, response.text
    return response.json()


def diagnose(client, oid, ids=(), request_id=None):
    return client.post(f'/work-orders/{oid}/diagnoses', json={
        'request_id': request_id or str(uuid4()), 'measurement_ids': list(ids)})


def test_complete_flow_preserves_evidence_original_and_correction(client, lab):
    oid = order(lab)
    mid = add(client, oid)['id']
    response = diagnose(client, oid, [mid])
    assert response.status_code == 201
    original = response.json()
    assert original['execution_status'] == 'SUCCEEDED'
    assert original['evidence_json'][0]['id'] == mid
    payload = {'decision': 'CORRECTED', 'review_note': '离线练习意见', 'replacement_text': '人工练习结论，不作真实维修依据'}
    path = f"/work-orders/{oid}/diagnoses/{original['id']}/review"
    review = client.put(path, json=payload)
    assert review.status_code == 200
    assert client.put(path, json=payload).json()['id'] == review.json()['id']
    history = client.get(f'/work-orders/{oid}/diagnoses').json()['items']
    assert len(history) == 2
    assert history[0]['producer_type'] == 'TECHNICIAN'
    assert history[1]['conclusion_text'] == original['conclusion_text']
    assert history[1]['review']['replacement_diagnosis_id'] == history[0]['id']
    assert client.get(f'/work-orders/{oid}').json()['status'] != 'COMPLETED'


@pytest.mark.parametrize('changes', [
    {'measurement_value': None}, {'measurement_value': ''}, {'measurement_value': 'NaN'},
    {'measurement_value': True}, {'measurement_value': '1000000000000'},
    {'measurement_value': '0.0000001'}, {'unit_code': 'A'}, {'target_label': '  '},
    {'event_at': '2026-01-01T00:00:00'}, {'source_type': 'GUESS'}, {'event_at': 0},
])
def test_invalid_measurements_never_persist(client, lab, changes):
    oid = order(lab)
    data = measurement()
    data.update(changes)
    assert client.post(f'/work-orders/{oid}/measurements', json=data).status_code == 422
    assert client.get(f'/work-orders/{oid}/measurements').json()['items'] == []


def test_zero_is_valid_and_measurement_request_replays(client, lab):
    oid = order(lab)
    data = measurement()
    data['measurement_value'] = '0'
    path = f'/work-orders/{oid}/measurements'
    first = client.post(path, json=data)
    assert first.status_code == 201
    assert client.post(path, json=data).json()['id'] == first.json()['id']
    data['measurement_value'] = '1'
    assert client.post(path, json=data).status_code == 409
    assert len(client.get(path).json()['items']) == 1


def test_cross_order_evidence_is_rejected_without_model_call(client, lab):
    left, right = order(lab), order(lab)
    mid = add(client, left)['id']
    assert diagnose(client, right, [mid]).status_code == 422
    assert lab.calls == 0
    assert client.get(f'/work-orders/{right}/diagnoses').json()['items'] == []


def test_replay_and_payload_conflict(client, lab):
    oid = order(lab)
    mid = add(client, oid)['id']
    key = str(uuid4())
    first = diagnose(client, oid, [mid], key).json()
    assert diagnose(client, oid, [mid], key).json()['id'] == first['id']
    assert diagnose(client, oid, [], key).status_code == 409
    assert lab.calls == 1


def test_concurrent_same_request_calls_runner_once_and_releases_connection(lab):
    oid = order(lab)
    entered, finish = Event(), Event()
    def runner(*args):
        assert lab.active_connections == 0
        entered.set()
        assert finish.wait(5)
        return '合成建议', {'mode': 'offline'}
    service = WorkshopService(lab.connect, runner)
    key = str(uuid4())
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(service.diagnose, oid, key, [])
        assert entered.wait(5)
        try:
            with pytest.raises(WorkshopError, match='原诊断仍在运行'):
                service.diagnose(oid, key, [])
            assert service.list_orders()[0]['id'] == oid
        finally:
            finish.set()
        assert future.result()['execution_status'] == 'SUCCEEDED'


def test_failure_is_persisted_and_cannot_be_reviewed(client, lab):
    oid = order(lab)
    lab.fail = True
    key = str(uuid4())
    row = diagnose(client, oid, request_id=key).json()
    assert row['execution_status'] == 'FAILED'
    assert row['error_code'] == 'MODEL_TIMEOUT'
    assert diagnose(client, oid, request_id=key).json()['id'] == row['id']
    assert lab.calls == 1
    assert client.put(f"/work-orders/{oid}/diagnoses/{row['id']}/review", json={'decision': 'ACCEPTED'}).status_code == 409


@pytest.mark.parametrize('payload', [
    {'decision': 'CORRECTED'}, {'decision': 'REJECTED', 'review_note': ' '},
    {'decision': 'ACCEPTED', 'replacement_text': '覆盖'},
])
def test_invalid_review_rejected(client, payload):
    assert client.put('/work-orders/1/diagnoses/1/review', json=payload).status_code == 422


def test_replacement_rolls_back_if_review_write_fails(lab):
    oid = order(lab)
    original = lab.service().diagnose(oid, str(uuid4()), [])
    class FailingRepository(WorkshopRepository):
        def add_review(self, *args):
            raise RuntimeError('synthetic-secret')
    service = WorkshopService(lab.connect, repository_factory=FailingRepository)
    with pytest.raises(WorkshopError) as caught:
        service.review(oid, original['id'], {'decision': 'CORRECTED', 'review_note': '理由', 'replacement_text': '修正'})
    assert 'synthetic-secret' not in str(caught.value)
    history = lab.service().diagnoses(oid)
    assert len(history) == 1 and history[0]['review'] is None


def test_tool_snapshot_does_not_follow_mutation_or_public_logs():
    snapshot = [{'id': 7, 'work_order_id': 2, 'measurement_value': '12', 'source_type': 'SIMULATOR'}]
    tool = measurement_tool(snapshot)
    snapshot[0]['work_order_id'] = 999
    first = tool.func()
    first['measurements'][0]['work_order_id'] = 88
    assert tool.func()['measurements'][0]['work_order_id'] == 2
    assert tool.func()['rule_result']['status'] == 'insufficient_evidence'


def test_selected_measurements_reach_first_model_call_without_optional_tool_call(monkeypatch):
    from langchain_core.messages import AIMessage
    from ebike_ai.diagnosis import agent_factory
    from ebike_ai.services.workshop import run_diagnosis
    original_factory = agent_factory.build_agent
    inputs = []

    class RecordingModel:
        def bind_tools(self, schemas):
            return self

        def invoke(self, messages):
            inputs.append(messages)
            return AIMessage(content='请复检')

    monkeypatch.setattr(agent_factory, 'build_agent',
                        lambda **kwargs: original_factory(llm=RecordingModel(), **kwargs))
    snapshot = [{'id': 7, 'work_order_id': 2, 'measurement_value': '0', 'source_type': 'SIMULATOR'}]
    _, result = run_diagnosis('灯不亮', snapshot)
    payload = json.loads(inputs[0][-1]['content'].split('\n', 1)[1])
    assert payload == {'reported_symptom': '灯不亮', 'selected_measurements': snapshot}
    assert result['input_measurement_ids'] == [7]
    assert result['measurement_delivery'] == 'initial_prompt_and_scoped_tool'
    assert result['tool_trace'] == []
    assert result['status'] == 'insufficient_evidence'


def test_unknown_commit_never_calls_model_or_retries():
    connection = MagicMock()
    connection.commit.side_effect = RuntimeError('synthetic-secret')
    repo = MagicMock()
    repo.order.return_value = {'status': 'RECEIVED', 'reported_symptom': '灯不亮'}
    repo.diagnosis_request.return_value = None
    repo.measurements.return_value = []
    runner = MagicMock()
    service = WorkshopService(lambda: connection, runner, lambda c: repo)
    with pytest.raises(WorkshopError) as error:
        service.diagnose(1, str(uuid4()), [])
    assert error.value.code == 'COMMIT_OUTCOME_UNKNOWN'
    runner.assert_not_called()
    connection.commit.assert_called_once()
    connection.close.assert_called_once()


def test_list_pagination_and_closed_order(client, lab):
    first, second = order(lab), order(lab)
    assert client.get('/work-orders?limit=1&offset=1').json()['items'][0]['id'] == first
    assert client.get('/work-orders?limit=101').status_code == 422
    connection = lab.connect()
    connection.raw.execute("UPDATE work_order SET status='CANCELLED' WHERE id=?", (second,))
    connection.commit()
    connection.close()
    assert diagnose(client, second).status_code == 409
