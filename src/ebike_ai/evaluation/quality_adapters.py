"""离线替身和显式真实服务组装，不向模型传入预期标签。"""

from copy import deepcopy
import json
from pathlib import Path

from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage

from ebike_ai.diagnosis.agent_factory import build_agent, build_llm
from ebike_ai.config import config
from ebike_ai.core.tool_registry import Tool, ToolRegistry, SearchArguments
from ebike_ai.evaluation.judges import (
    KeywordJudge, FormatJudge, HallucinationJudge, ToolCallJudge, RobustnessJudge, EvidenceJudge,
)
from ebike_ai.evaluation.quality_runner import fingerprint
from ebike_ai.knowledge import validate_chunks
from ebike_ai.tools.knowledge_tools import create_knowledge_tools
from ebike_ai.diagnosis.voltage_rules import battery_data_with_rules

OFFLINE_CONTENT = "合成契约片段：本车故障原因尚待确认，需补充检查依据，不能根据历史类比确认损坏。"
OFFLINE_VERSION = fingerprint(OFFLINE_CONTENT)
OFFLINE_CHUNK = validate_chunks([{
    "doc_id": "SYNTHETIC", "version": OFFLINE_VERSION,
    "chunk_id": f"SYNTHETIC-{OFFLINE_VERSION[:12]}-0000", "source": "offline-fixture-only",
    "content": OFFLINE_CONTENT, "confirmation": "confirmed", "source_kind": "reference",
    "provenance_status": "complete",
}])[0]


class FixedEmbeddings(Embeddings):
    """固定假向量，仅用于离线契约；不能证明真实语义检索质量。"""
    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


class FixedModel:
    """不读取预期关键词或故障标签，始终先检索再返回固定保守回答。"""
    def bind_tools(self, schemas):
        return self

    def invoke(self, messages):
        if messages[-1]["role"] != "tool":
            return AIMessage(content="", tool_calls=[{
                "id": "offline-search", "name": "search_repair_knowledge", "args": {"query": "离线契约"},
            }])
        return AIMessage(content="🔧 原因待确认。📊 资料只供参考。🛠️ 补充检查。📦 配件待确认。"
                         f"[来源:{OFFLINE_CHUNK['chunk_id']}]")


class FixedJudgeModel:
    """固定评委回复只验证适配流程，不能用其得分宣称无幻觉。"""
    def invoke(self, prompt):
        return AIMessage(content="无幻觉")


class StrictJudgeModel:
    """拒绝无法识别的评委输出，交由统一执行器记为评委错误。"""
    def __init__(self, model):
        self.model = model

    def invoke(self, prompt):
        response = self.model.invoke(prompt)
        content = response.content.strip()
        if content != "无幻觉" and content != "有幻觉" and not content.startswith("有幻觉："):
            raise ValueError("评委输出格式不合法")
        # 防止解释文字中的“无幻觉”触发旧 Judge 的子串判断。
        return AIMessage(content="无幻觉" if content == "无幻觉" else "有幻觉")


def make_judges(model):
    """复用六类 Judge，通过统一执行器规范状态和错误。"""
    return [KeywordJudge(), FormatJudge(), HallucinationJudge(StrictJudgeModel(model)),
            ToolCallJudge(), RobustnessJudge(), EvidenceJudge()]


def live_preflight():
    """真实模式先验证凭据和知识库；任何失败都不能自动退回离线。"""
    if not config.llm.api_key.strip() or not config.embedding.api_key.strip():
        raise ValueError("LIVE_KEY_MISSING：真实模式需要 DASHSCOPE_API_KEY")
    root = Path(config.path.chroma_db)
    if not (root / "chroma.sqlite3").is_file() or not (root / "evidence_manifest.json").is_file():
        raise ValueError("LIVE_KNOWLEDGE_MISSING：请先准备带来源版本的知识库")
    try:
        manifest = json.loads((root / "evidence_manifest.json").read_text(encoding="utf-8"))
        if manifest["schema_version"] != 1 or not manifest["collection_name"].startswith("repair_evidence_"):
            raise ValueError()
        return fingerprint(manifest)
    except (OSError, ValueError, KeyError, TypeError):
        raise ValueError("LIVE_KNOWLEDGE_INVALID：知识库清单无效") from None


def adapters(mode, max_iter):
    """每轮独立模型和注册中心；测量始终来自测试集，非真实硬件。"""
    if mode not in {"offline", "live"}:
        raise ValueError("执行模式无效")
    knowledge_version = live_preflight() if mode == "live" else OFFLINE_VERSION
    judge_model = build_llm() if mode == "live" else FixedJudgeModel()

    def factory(case):
        registry = ToolRegistry()
        registry.register(Tool("get_battery_data", "测试集测量，非实时车辆数据",
                               lambda: deepcopy(case["hardware_data"]), output_validator=battery_data_with_rules))
        if mode == "live":
            for tool in create_knowledge_tools():
                registry.register(tool)
        else:
            embedding = FixedEmbeddings()
            vectors = embedding.embed_documents([OFFLINE_CONTENT])

            def search(query):
                query_vector = embedding.embed_query(query)
                return [deepcopy(OFFLINE_CHUNK)] if query_vector == vectors[0] else []

            registry.register(Tool("search_repair_knowledge", "合成来源和固定假检索，仅验证契约", search,
                                   args_model=SearchArguments, output_validator=validate_chunks))
        return build_agent(llm=build_llm() if mode == "live" else FixedModel(), registry=registry, max_iter=max_iter)

    return factory, make_judges(judge_model), knowledge_version
