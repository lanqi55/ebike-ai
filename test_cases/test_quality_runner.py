"""逐轮统计、错误边界及离线替身验证，不调用外部服务。"""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from ebike_ai.config import PROJECT_ROOT, config
from ebike_ai.core.failures import DiagnosisError
from ebike_ai.evaluation.quality_adapters import adapters, live_preflight, StrictJudgeModel
from ebike_ai.evaluation.quality_runner import load_dataset, execute, summarize

pytestmark = pytest.mark.unit
DATASET = PROJECT_ROOT / "src/ebike_ai/evaluation/test_cases.json"


@pytest.fixture
def cases():
    return load_dataset(DATASET)


def test_dataset_preserves_all_32_cases_and_stable_ids(cases, tmp_path):
    assert len(cases) == len({c["case_id"] for c in cases}) == 32
    original = json.loads(DATASET.read_text(encoding="utf-8"))
    target = tmp_path / "cases.json"
    target.write_text(json.dumps(list(reversed(original))), encoding="utf-8")
    assert {c["case_id"] for c in load_dataset(target)} == {c["case_id"] for c in cases}
    assert all(c["label_status"] == "unverified_legacy" for c in cases)


@pytest.mark.parametrize("change", ["empty", "keywords", "bool_voltage", "nan", "total", "duplicate", "tool"])
def test_invalid_dataset_stops_before_execution(change, tmp_path):
    data = json.loads(DATASET.read_text(encoding="utf-8"))[:1]
    if change == "empty":
        data = []
    elif change == "keywords":
        data[0]["expect_keywords"] = []
    elif change == "bool_voltage":
        data[0]["hardware_data"]["cell1"] = True
    elif change == "nan":
        data[0]["hardware_data"]["cell1"] = float("nan")
    elif change == "total":
        data[0]["hardware_data"]["total_vol"] = 100
    elif change == "duplicate":
        data *= 2
    else:
        data[0]["expect_tool"] = "unknown"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="DATASET_INVALID"):
        load_dataset(path)


def test_all_offline_cases_use_real_agent_without_network_or_label_leakage(cases, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("离线流程不应联网或创建真实客户端")
    monkeypatch.setattr("socket.socket.connect", forbidden)
    monkeypatch.setattr("ebike_ai.evaluation.quality_adapters.build_llm", forbidden)
    factory, judges, _ = adapters("offline", 4)
    records = execute(cases, factory, judges)
    assert len(records) == 32
    assert {r["status"] for r in records} == {"completed"}
    assert all(len(r["judges"]) == 6 and r["metrics"]["tool_calls"] == 1 for r in records)
    changed = deepcopy(cases[0])
    changed["expect_keywords"] = ["不可泄漏标签"]
    changed["expect_tool"] = ""
    assert factory(changed).run(changed["fault_text"])[0] == records[0]["answer"]
    assert "不可泄漏标签" not in records[0]["answer"]


class BrokenJudge:
    name = "坏评委"
    def judge(self, *args):
        raise RuntimeError("Authorization: Bearer do-not-export")


class GoodJudge:
    name = "好评委"
    def judge(self, *args):
        return {"passed": True, "score": 1, "detail": "通过"}


def test_failures_abstentions_and_judge_errors_remain_in_denominators(cases):
    class Agent:
        def __init__(self, status):
            self.status = status
        def run(self, query):
            state = {"status": self.status, "tool_trace": [
                {"success": True, "elapsed": 1}, {"success": False, "elapsed": 3}]}
            if self.status == "failed":
                raise DiagnosisError("AGENT_ITERATION_LIMIT", state)
            return "固定答案", state
    modes = iter(["completed", "failed", "insufficient_evidence"])
    records = execute(cases[:1], lambda c: Agent(next(modes)), [BrokenJudge(), GoodJudge()], runs=3)
    report = summarize(records)
    assert report["run_count"] == 3 and report["max_iter_count"] == 1
    assert report["tool_success_rate"] == 0.5 and report["tool_latency_seconds"] == 2
    assert report["judges"]["坏评委"]["error"] == 2
    assert report["judges"]["坏评委"]["pass_rate"] == 0
    assert report["judges"]["好评委"]["passed"] == 2
    assert records[1]["judges"][0]["status"] == "skipped"
    assert "do-not-export" not in json.dumps(records)


def test_no_tools_has_no_success_rate_and_none_judgment_is_not_a_pass(cases):
    class Agent:
        def run(self, query):
            return "补证", {"status": "insufficient_evidence", "tool_trace": []}
    class Judge:
        name = "证据"
        def judge(self, *args):
            return {"passed": None, "score": None}
    row = execute(cases[:1], lambda c: Agent(), [Judge()])[0]
    assert row["judges"][0]["status"] == "undetermined"
    result = summarize([row])
    assert result["tool_success_rate"] is None
    assert result["judges"]["证据"]["pass_rate"] is None


def test_live_missing_key_stops_without_offline_fallback(monkeypatch):
    monkeypatch.setattr(config.llm, "api_key", "")
    with pytest.raises(ValueError, match="LIVE_KEY_MISSING"):
        adapters("live", 4)


def test_live_missing_knowledge_stops_before_model_creation(monkeypatch, tmp_path):
    monkeypatch.setattr(config.llm, "api_key", "placeholder")
    monkeypatch.setattr(config.embedding, "api_key", "placeholder")
    monkeypatch.setattr(config.path, "chroma_db", str(tmp_path))
    with pytest.raises(ValueError, match="LIVE_KNOWLEDGE_MISSING"):
        live_preflight()


def test_malformed_judge_response_is_error_not_false_success():
    class Model:
        def invoke(self, prompt):
            return type("Response", (), {"content": "不是无幻觉"})()
    with pytest.raises(ValueError):
        StrictJudgeModel(Model()).invoke("测试")
