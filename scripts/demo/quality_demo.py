"""第六周失败定位演示：真实 Agent 配假模型，比较数据明确标为合成。"""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from ebike_ai.diagnosis.agent_factory import build_agent
from ebike_ai.config import PROJECT_ROOT
from ebike_ai.core.tool_registry import Tool, ToolRegistry, SearchArguments
from ebike_ai.evaluation.quality_adapters import FixedModel, OFFLINE_CHUNK, OFFLINE_VERSION, adapters
from ebike_ai.evaluation.quality_report import compare_reports, make_report, write_report
from ebike_ai.evaluation.quality_runner import execute, fingerprint, load_dataset, summarize
from ebike_ai.knowledge import validate_chunks


def run_demo(directory):
    """验证五种失败边界，并生成明确标注的合成退步对比。"""
    cases = load_dataset(PROJECT_ROOT / "src/ebike_ai/evaluation/test_cases.json")[:1]
    factory, judges, version = adapters("offline", 4)

    def scenario_factory(mode):
        def create(case):
            registry = ToolRegistry()
            def search(query):
                if mode == "tool_failure":
                    raise TimeoutError("固定工具超时")
                return [] if mode == "insufficient" else [deepcopy(OFFLINE_CHUNK)]
            registry.register(Tool("search_repair_knowledge", "合成场景检索", search,
                                   args_model=SearchArguments, output_validator=validate_chunks))
            return build_agent(llm=FixedModel(), registry=registry, max_iter=1 if mode == "iteration_limit" else 4)
        return create

    class BrokenJudge:
        name = "演示评委异常"
        def judge(self, *args):
            raise ValueError("合成评委异常")

    scenarios = []
    for name, expected, code in [("normal", "completed", None), ("tool_failure", "failed", "TOOL_TIMEOUT"),
                                  ("iteration_limit", "failed", "AGENT_ITERATION_LIMIT"),
                                  ("insufficient", "insufficient_evidence", None), ("judge_error", "completed", None)]:
        row = execute(cases, scenario_factory(name), judges + ([BrokenJudge()] if name == "judge_error" else []))[0]
        passed = row["status"] == expected and row["error_code"] == code
        if name == "judge_error":
            passed = passed and row["judges"][-1]["status"] == "error"
        scenarios.append({"scenario": name, "expected_status": expected, "passed": passed, "record": row})

    baseline = make_report(cases, execute(cases, factory, judges), mode="offline", runs=1, max_iter=4,
                           knowledge_version=version, dataset_version=fingerprint(cases))
    baseline["metadata"]["demonstration"] = "合成比较，仅演示变化定位，不是实际版本质量退步"
    current = deepcopy(baseline)
    target = next(j for j in current["records"][0]["judges"] if j["name"] == "格式合规率")
    target.update(status="failed", score=0, detail="合成退步示例：模拟缺少格式板块")
    current["summary"] = summarize(current["records"])
    current["comparison"] = compare_reports(baseline, current)
    write_report(baseline, Path(directory) / "baseline")
    write_report(current, Path(directory) / "current")
    regression = current["comparison"]["regressions"]
    passed = all(s["passed"] for s in scenarios) and len(regression) == 1 and regression[0]["dimension"] == "格式合规率"
    result = {"synthetic": True, "passed": passed, "scenarios": scenarios, "regressions": regression,
              "limitation": "预设错误场景和人工修改的比较数据，仅验证报告与定位逻辑，不是模型准确率或真实历史趋势。"}
    (Path(directory) / "demo.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main(argv=None):
    """演示失败非零退出，保留成功和失败场景供复盘。"""
    parser = argparse.ArgumentParser(description="第六周离线质量报告演示")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "reports/week6/demo")
    args = parser.parse_args(argv)
    destination = args.output / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8])
    with patch("socket.socket.connect", side_effect=RuntimeError("离线演示禁止联网")):
        result = run_demo(destination)
    print(f"场景：{sum(s['passed'] for s in result['scenarios'])}/{len(result['scenarios'])}；报告：{destination}")
    print(result["limitation"])
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
