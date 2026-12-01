"""报告可追溯性、比较拒绝条件及命令退出码回归。"""

from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

from ebike_ai.config import PROJECT_ROOT, config
from ebike_ai.evaluation import quality
from ebike_ai.evaluation.quality_adapters import adapters
from ebike_ai.evaluation.quality_report import compare_reports, make_report, write_report
from ebike_ai.evaluation.quality_runner import execute, fingerprint, load_dataset

pytestmark = pytest.mark.unit


@pytest.fixture
def report():
    cases = load_dataset(PROJECT_ROOT / "src/ebike_ai/evaluation/test_cases.json")[:2]
    factory, judges, version = adapters("offline", 4)
    records = execute(cases, factory, judges)
    return make_report(cases, records, mode="offline", runs=1, max_iter=4,
                       knowledge_version=version, dataset_version=fingerprint(cases))


def test_json_excel_preserve_details_redact_credentials_and_escape_formulas(report, tmp_path, monkeypatch):
    monkeypatch.setattr(config.llm, "api_key", "secret-fixture-token")
    report["records"][0]["answer"] = '=HYPERLINK("https://example.test") secret-fixture-token'
    report["records"][0]["evidence"]["hardware_data"] = "Authorization: Bearer hidden-token"
    output = write_report(report, tmp_path / "run")
    raw = (output / "report.json").read_text(encoding="utf-8")
    assert "secret-fixture-token" not in raw and "hidden-token" not in raw
    data = json.loads(raw)
    assert len(data["records"]) == 2 and len(data["records"][0]["judges"]) == 6
    workbook = load_workbook(output / "report.xlsx")
    assert workbook.sheetnames == ["元信息", "汇总", "逐轮结果", "评委明细", "证据", "待核查", "版本比较"]
    assert workbook["评委明细"].max_row == 13
    assert all(cell.data_type != "f" for sheet in workbook for row in sheet for cell in row)
    workbook.close()
    with pytest.raises(FileExistsError):
        write_report(report, output)


@pytest.mark.parametrize("field,value", [("mode", "live"), ("dataset_sha256", "other"), ("runs", 2),
                                        ("knowledge_version", "other"), ("settings", {}), ("synthetic", False)])
def test_incompatible_reports_are_not_compared(report, field, value):
    previous = deepcopy(report)
    previous["metadata"][field] = value
    result = compare_reports(previous, report)
    assert result["comparable"] is False and field in result["fields"]


def test_comparison_locates_regression_by_case_run_and_dimension(report):
    changed = deepcopy(report)
    judge = next(j for j in changed["records"][0]["judges"] if j["status"] == "passed")
    judge["status"] = "failed"
    result = compare_reports(report, changed)
    assert result["comparable"] is True
    assert result["regressions"] == [{"case_id": report["records"][0]["case_id"], "run": 1,
                                      "dimension": judge["name"], "before": "passed", "after": "failed"}]
    assert compare_reports(report, report)["changes"] == []


def test_partial_and_invalid_baselines_are_rejected(report):
    bad = deepcopy(report)
    bad["records"].pop()
    assert compare_reports(bad, report)["comparable"] is False
    assert compare_reports({}, report)["comparable"] is False


def test_cli_default_offline_writes_report_and_quality_gate_is_explicit(tmp_path, monkeypatch):
    monkeypatch.setattr(config.llm, "api_key", "")
    monkeypatch.setattr("socket.socket.connect", lambda *a: pytest.fail("禁止联网"))
    assert quality.main(["--limit", "2", "--output", str(tmp_path)]) == 0
    paths = list(tmp_path.glob("*/report.json"))
    assert len(paths) == 1
    data = json.loads(paths[0].read_text(encoding="utf-8"))
    assert data["metadata"]["mode"] == "offline" and data["metadata"]["synthetic"] is True
    assert data["summary"]["attention"]
    assert quality.main(["--limit", "2", "--output", str(tmp_path), "--fail-on-quality"]) == 1
    assert len(list(tmp_path.glob("*/report.json"))) == 2


def test_cli_requires_explicit_live_permission_and_key(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        quality.main(["--mode", "live"])
    assert exc.value.code == 2
    monkeypatch.setattr(config.llm, "api_key", "")
    assert quality.main(["--mode", "live", "--allow-live", "--output", str(tmp_path)]) == 2
    assert "LIVE_KEY_MISSING" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_cli_agent_failure_retains_report_and_returns_nonzero(tmp_path, monkeypatch):
    from ebike_ai.core.failures import DiagnosisError
    class Failed:
        def run(self, query):
            raise DiagnosisError("TOOL_TIMEOUT", {"tool_trace": [
                {"name": "search_repair_knowledge", "success": False, "elapsed": 2}]})
    monkeypatch.setattr(quality, "adapters", lambda *a: (lambda c: Failed(), [], "fixed"))
    assert quality.main(["--limit", "1", "--output", str(tmp_path)]) == 1
    result = json.loads(next(tmp_path.glob("*/report.json")).read_text(encoding="utf-8"))
    assert result["records"][0]["error_code"] == "TOOL_TIMEOUT"
    assert result["summary"]["tool_success_rate"] == 0
    assert result["summary"]["tool_latency_seconds"] == 2


def test_excel_failure_retains_json(report, tmp_path, monkeypatch):
    monkeypatch.setattr("openpyxl.Workbook.save", lambda *a: (_ for _ in ()).throw(OSError("模拟失败")))
    with pytest.raises(OSError):
        write_report(report, tmp_path / "partial")
    assert (tmp_path / "partial/report.json").is_file()


def test_failure_demo_uses_real_agent_and_labels_synthetic_comparison(tmp_path, monkeypatch):
    from scripts.week6_quality_demo import run_demo
    monkeypatch.setattr("socket.socket.connect", lambda *a: pytest.fail("演示禁止联网"))
    result = run_demo(tmp_path / "demo")
    assert result["passed"] is True and len(result["scenarios"]) == 5
    assert result["regressions"][0]["dimension"] == "格式合规率"
    saved = json.loads((tmp_path / "demo/current/report.json").read_text(encoding="utf-8"))
    assert saved["metadata"]["synthetic"] is True
    assert "合成" in saved["metadata"]["demonstration"]


def test_incompatible_cli_baseline_returns_nonzero_but_retains_report(report, tmp_path):
    report["metadata"]["mode"] = "live"
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    assert quality.main(["--limit", "2", "--baseline", str(path), "--output", str(tmp_path / "runs")]) == 2
    saved = json.loads(next((tmp_path / "runs").glob("*/report.json")).read_text(encoding="utf-8"))
    assert saved["comparison"]["comparable"] is False
