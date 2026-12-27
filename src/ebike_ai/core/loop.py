"""与具体工具及业务规则解耦的模型调用循环。"""

from ebike_ai.core.memory import ShortTermMemory
from ebike_ai.core.state import AgentState
from ebike_ai.core.tool_registry import ToolResult
from ebike_ai.core.failures import DiagnosisError, call_dependency, ERRORS
from ebike_ai.config import config
from ebike_ai.utils.logger import get_logger
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
import json
import time

logger = get_logger(__name__)


class ModelToolCall(BaseModel):
    """先验证整批工具调用协议，避免不完整调用进入执行阶段。"""
    model_config = ConfigDict(strict=True)
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    args: dict[str, JsonValue]


class RunPolicy:
    """每次运行新建一份策略。返回替代答复时结束本轮，不写入成功历史。"""

    def __init__(self, registry):
        self.system_prompt = "根据已注册工具提供的信息回答用户问题。"

    def initial_fields(self) -> dict:
        return {}

    def on_tool(self, name: str, result: ToolResult, state: AgentState) -> str | None:
        return None

    def on_answer(self, answer: str, state: AgentState) -> str | None:
        return None


class AgentLoop:
    """负责工具调用协议、执行轨迹、历史和终止条件。"""

    def __init__(self, llm, registry, max_iter=10, *, policy_factory=RunPolicy):
        self.policy_factory = policy_factory
        self.llm = llm
        self.registry = registry
        self.max_iter = max_iter
        # 统一绑定工具，保证 self.llm 一定带工具
        self.llm = self.llm.bind_tools(self.registry.get_schemas())
        self.memory = ShortTermMemory(max_turns=5)

    def run(self, user_query: str) -> tuple[str, AgentState]:
        """执行一次请求；失败携带可评测状态，但不进入短期成功历史。"""
        policy = self.policy_factory(self.registry)
        state: AgentState = {
            **policy.initial_fields(),
            "user_query": user_query,
            "final_answer": "", "iteration_count": 0, "tool_trace": [],
            "status": "running", "error_code": None,
        }
        try:
            return self._run(user_query, state, policy)
        except DiagnosisError as exc:
            state["status"] = "failed"
            state["error_code"] = exc.code
            exc.state = state
            raise

    def _run(self, user_query: str, state: AgentState, policy: RunPolicy) -> tuple[str, AgentState]:
        def insufficient(answer):
            state["status"] = "insufficient_evidence"
            state["final_answer"] = answer
            return answer, state

        # 对话历史
        messages = [
            {"role": "system", "content": policy.system_prompt},
        ]
        # 如果之前有对话历史，注入进来
        if self.memory.buffer:
            history_text = self.memory.to_string()
            messages.append({"role": "user", "content": f"以下是我们之前的对话记录：\n{history_text}"})

        messages.append({"role": "user", "content": user_query})

        for i in range(self.max_iter):
            # 把对话历史发给 LLM，LLM 返回一个回复
            state["iteration_count"] = i + 1
            response = self._call_llm(messages)

            # 拿到 LLM 回复的文字和工具调用请求
            ai_text = getattr(response, "content", None)
            tool_calls = getattr(response, "tool_calls", None)
            if not isinstance(ai_text, str) or getattr(response, "invalid_tool_calls", None):
                raise DiagnosisError("MODEL_RESPONSE_INVALID")

            # 情况A：LLM 没要调工具 → 它就是最终回答
            if not tool_calls:
                if tool_calls not in (None, []) or not ai_text.strip():
                    raise DiagnosisError("MODEL_RESPONSE_INVALID")
                fallback = policy.on_answer(ai_text, state)
                if fallback is not None:
                    return insufficient(fallback)
                state["final_answer"] = ai_text
                state["status"] = "completed"
                self.memory.add(user_query, state["final_answer"])
                return ai_text, state

            # 情况B：LLM 要调工具 → 帮它执行
            # 把 LLM 的回复加入对话历史
            try:
                if not isinstance(tool_calls, list):
                    raise ValueError("工具调用必须为列表")
                calls = [ModelToolCall.model_validate(tc) for tc in tool_calls]
                if len({tc.id for tc in calls}) != len(calls):
                    raise ValueError("工具调用标识重复")
            except (ValidationError, ValueError):
                raise DiagnosisError("MODEL_RESPONSE_INVALID") from None
            # model_dump() 是 LangChain 内部结构，不等于模型消息协议。
            messages.append({"role": "assistant", "content": ai_text, "tool_calls": [
                {"id": tc.id, "type": "function", "function": {
                    "name": tc.name, "arguments": json.dumps(tc.args, ensure_ascii=False),
                }} for tc in calls
            ]})

            # 对每个工具调用，执行它并把结果加入对话
            for tc in calls:
                tool_name = tc.name
                tool_args = tc.args
                start = time.monotonic()
                result = self.registry.execute(tool_name, tool_args)    # 执行工具
                elapsed = time.monotonic() - start
                if elapsed > 5:
                    logger.warning("工具调用耗时 %.1fs，超过 5s 告警阈值", elapsed)
                outcome = ToolResult.model_validate_json(result)
                success = outcome.ok

                # 记录工具调用轨迹，供评测框架统计（成功率、延迟等指标）
                state["tool_trace"].append({
                    "iteration": i + 1,
                    "name": tool_name,
                    "args": tool_args,
                    "elapsed": round(elapsed, 3),
                    "success": success,
                    "error_code": outcome.error.code if outcome.error else None,
                })

                fallback = policy.on_tool(tool_name, outcome, state)
                if not success:
                    # 策略可以记录失败结果，但不能将失败降级为成功。
                    code = outcome.error.code
                    raise DiagnosisError(code if code in ERRORS else "TOOL_FAILED")
                if fallback is not None:
                    return insufficient(fallback)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": result})
            # 回到循环开头，让 LLM 看工具结果继续思考

        raise DiagnosisError("AGENT_ITERATION_LIMIT")

    def _call_llm(self, message):
        """只有暂时性网络错误可以重试，错误文本由依赖边界清除。"""
        return call_dependency(
            lambda: self.llm.invoke(message), dependency="MODEL",
            attempts=config.llm.max_attempts, delay=config.llm.retry_delay,
        )
