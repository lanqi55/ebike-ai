"""使用其他领域的工具验证执行循环和策略生命周期。"""

from types import SimpleNamespace

import pytest

from ebike_ai.core.loop import AgentLoop, RunPolicy
from ebike_ai.core.react_loop import AgentLoop as RepairLoop
from ebike_ai.core.failures import DiagnosisError
from ebike_ai.core.tool_registry import Tool, ToolRegistry

pytestmark = pytest.mark.unit


class Model:
    def bind_tools(self, schemas):
        return self

    def invoke(self, messages):
        self.prompt = messages[0]["content"]
        if messages[-1]["role"] == "tool":
            return SimpleNamespace(content="可借", tool_calls=[])
        return SimpleNamespace(content="", tool_calls=[{"id": "a", "name": "stock", "args": {}}])


class StockPolicy(RunPolicy):
    def __init__(self, registry):
        self.system_prompt = "仅查询馆藏"
        self.seen = 0

    def on_tool(self, name, result, state):
        self.seen += 1
        state["checks"] = self.seen
        if not result.ok or not result.data:
            return "暂不能确认库存"


def test_policy_is_fresh_even_when_success_history_is_shared():
    registry = ToolRegistry()
    registry.register(Tool("stock", "馆藏", lambda: 1))
    model = Model()
    agent = AgentLoop(model, registry, policy_factory=StockPolicy)
    for _ in range(2):
        answer, state = agent.run("能借吗")
        assert answer == "可借" and model.prompt == "仅查询馆藏"
        assert state["checks"] == 1 and "hardware_data" not in state and "retrieved_docs" not in state
    assert len(agent.memory.buffer) == 2


def test_fallback_skips_success_history_and_tool_errors_take_priority():
    registry = ToolRegistry()
    registry.register(Tool("stock", "馆藏", lambda: 0))
    agent = AgentLoop(Model(), registry, policy_factory=StockPolicy)
    answer, state = agent.run("能借吗")
    assert answer == "暂不能确认库存" and state["status"] == "insufficient_evidence"
    assert not agent.memory.buffer
    with pytest.raises(DiagnosisError) as exc:
        AgentLoop(Model(), ToolRegistry(), policy_factory=StockPolicy).run("能借吗")
    assert exc.value.code == "TOOL_NOT_FOUND"
    assert exc.value.state["status"] == "failed"


def test_original_entrypoint_defaults_to_repair_policy():
    registry = ToolRegistry()
    registry.register(Tool("stock", "馆藏", lambda: 1))
    registry.register(Tool("search_repair_knowledge", "维修资料", lambda: []))
    model = Model()
    answer, state = RepairLoop(model, registry).run("测试")
    assert "电动车" in model.prompt and "证据不足" in answer
    assert state["retrieved_docs"] == state["hardware_data"] == ""
