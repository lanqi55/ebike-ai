"""离线馆藏查询示例。运行 python -m examples.library_agent 生成独立报告。"""

import json
from types import SimpleNamespace
from uuid import uuid4

from pydantic import Field

from ebike_ai.config import PROJECT_ROOT
from ebike_ai.core.loop import AgentLoop, RunPolicy
from ebike_ai.core.tool_registry import NoArguments, Tool, ToolRegistry
from ebike_ai.evaluation.quality_report import build_report, write_report
from ebike_ai.evaluation.runner import execute, fingerprint

CATALOG = {"软件测试": 2, "数据库原理": 0}
CASES = [
    {"case_id": "LIB-1", "query": "软件测试", "expected": "在架 2 本"},
    {"case_id": "LIB-2", "query": "数据库原理", "expected": "在架 0 本"},
    {"case_id": "LIB-3", "query": "未收录图书", "expected": "未收录"},
]
CASES = [dict(case, category="馆藏", label_status="synthetic") for case in CASES]


class Title(NoArguments):
    title: str = Field(min_length=1, max_length=100)


class LibraryPolicy(RunPolicy):
    def __init__(self, registry):
        self.system_prompt = "使用馆藏查询工具，区分未收录和在架零本。"

    def on_tool(self, name, result, state):
        if result.ok:
            state["stock"] = result.data


class LibraryModel:
    """只接收对话和工具结果，不能读取用例预期。"""

    def bind_tools(self, schemas):
        self.tool = schemas[0]["function"]["name"]
        return self

    def invoke(self, messages):
        last = messages[-1]
        if last["role"] == "user":
            call = {"id": "lookup", "name": self.tool, "args": {"title": last["content"]}}
            return SimpleNamespace(content="", tool_calls=[call])
        stock = json.loads(last["content"])["data"]
        return SimpleNamespace(content="未收录" if stock is None else f"在架 {stock} 本", tool_calls=[])


def factory(case):
    registry = ToolRegistry()
    registry.register(Tool("search_books", "按书名查询馆藏", lambda title: CATALOG.get(title), args_model=Title))
    return AgentLoop(LibraryModel(), registry, max_iter=2, policy_factory=LibraryPolicy)


class CatalogJudge:
    name = "馆藏结果与调用"

    def judge(self, case, answer, state):
        trace = state["tool_trace"]
        passed = (answer == case["expected"] and len(trace) == 1 and trace[0]["success"]
                  and trace[0]["name"] == "search_books" and trace[0]["args"] == {"title": case["query"]})
        return {"passed": passed, "score": float(passed)}


def run_demo(directory):
    records = execute(CASES, factory, [CatalogJudge()], evidence_fields=("stock",))
    report = build_report(
        CASES, records, mode="offline", runs=1, max_iter=2, knowledge_version=fingerprint(CATALOG),
        dataset_version=fingerprint(CASES), settings={"model": "library-stub-v1"}, label_status="synthetic",
        limitations="固定馆藏与假模型，仅验证工具协议和测评流程。",
    )
    write_report(report, directory)
    return report


if __name__ == "__main__":
    directory = PROJECT_ROOT / "reports/library" / uuid4().hex[:10]
    result = run_demo(directory)
    print(f"馆藏演练共 {len(result['records'])} 条，报告位于 {directory}")
    raise SystemExit(int(bool(result["summary"]["attention"])))
