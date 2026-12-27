"""用独立的馆藏场景验证两种报告统计口径。"""

import json

import pytest

from ebike_ai.evaluation.agent_tester import AgentTester
from ebike_ai.evaluation.quality_report import compare_reports
from ebike_ai.evaluation.runner import execute
from examples.library_agent import CASES, CatalogJudge, factory, run_demo

pytestmark = pytest.mark.integration


def test_library_offline_without_repair_fields(tmp_path, monkeypatch):
    monkeypatch.setattr("socket.socket.connect", lambda *a: pytest.fail("不应联网"))
    report = run_demo(tmp_path / "library")
    assert (tmp_path / "library/report.xlsx").is_file()
    saved = json.loads((tmp_path / "library/report.json").read_text(encoding="utf-8"))
    assert compare_reports(report, saved)["comparable"]
    assert report["summary"]["attention"] == []
    assert report["summary"]["tool_success_rate"] == 1
    assert [row["evidence"]["stock"] for row in report["records"]] == [2, 0, None]
    assert all("fault_text" not in row and "hardware_data" not in row["evidence"] for row in saved["records"])


def test_legacy_summary_accepts_new_input_and_recreates_agents():
    created = []

    def create(case):
        created.append(factory(case))
        return created[-1]

    rows = AgentTester(create, [CatalogJudge()], runs=2, input_key="query").test(CASES)
    assert all(row[CatalogJudge.name] == 1 for row in rows)
    assert len({id(a) for a in created}) == 6
    assert all(len(a.memory.buffer) == 1 for a in created)


def test_failure_semantics_stay_distinct():
    class Failed:
        def run(self, query):
            return "", {"status": "failed", "error_code": "TOOL_TIMEOUT"}

    def create(case):
        return Failed()

    row = AgentTester(create, [CatalogJudge()], runs=1, input_key="query").test(CASES[:1])[0]
    record = execute(CASES[:1], create, [CatalogJudge()])[0]
    assert row["failure_count"] == 1 and row[CatalogJudge.name] == 0
    assert record["judges"][0]["status"] == "skipped"
    assert record["error_code"] == "TOOL_TIMEOUT"


def test_repeated_judge_names_are_rejected():
    with pytest.raises(ValueError, match="重名"):
        AgentTester(factory, [CatalogJudge(), CatalogJudge()])
