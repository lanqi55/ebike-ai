from ebike_ai.core.tool_registry import Tool, ToolRegistry
from ebike_ai.core.react_loop import AgentLoop
from ebike_ai.tools.knowledge_tools import create_knowledge_tools
from ebike_ai.evaluation.judges import KeywordJudge, FormatJudge, HallucinationJudge, ToolCallJudge, RobustnessJudge
from ebike_ai.evaluation.agent_tester import AgentTester
from ebike_ai.evaluation.judges import EvidenceJudge
from ebike_ai.diagnosis.voltage_rules import battery_data_with_rules


def evaluate(cases, llm, judge_llm, runs=3):
    """批量评测：每个用例跑 runs 次，返回各维度通过率列表"""
    judges = [KeywordJudge(), FormatJudge(), HallucinationJudge(judge_llm), ToolCallJudge(), RobustnessJudge(), EvidenceJudge()]

    def factory(case):
        registry = ToolRegistry()
        registry.register(Tool("get_battery_data", "读取电池电压", lambda: case["hardware_data"],
                               output_validator=battery_data_with_rules))
        for tool in create_knowledge_tools():
            registry.register(tool)
        return AgentLoop(llm=llm, registry=registry, max_iter=10)

    return AgentTester(factory, judges, runs=runs).test(cases)
