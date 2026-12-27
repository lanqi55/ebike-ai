"""兼容原有维修入口，集中处理通义客户端配置及默认维修策略。"""

from langchain_community.chat_models import ChatTongyi

from ebike_ai.config import config
from ebike_ai.core.loop import AgentLoop as BaseAgentLoop
from ebike_ai.diagnosis.policy import RepairPolicy
from ebike_ai.utils.logger import protect_sdk_logs


class AgentLoop(BaseAgentLoop):
    """旧调用方默认启用完整维修证据检查。"""

    def __init__(self, llm, registry, max_iter=10, *, policy_factory=RepairPolicy):
        protect_sdk_logs()
        if isinstance(llm, ChatTongyi):
            # 评测也可直接传入客户端；复制后关闭嵌套重试，不改动调用方对象。
            model_kwargs = {"request_timeout": config.llm.request_timeout, **llm.model_kwargs}
            llm = llm.model_copy(update={"max_retries": 1, "model_kwargs": model_kwargs})
        super().__init__(llm, registry, max_iter, policy_factory=policy_factory)
