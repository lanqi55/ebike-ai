"""维修评测数据校验与历史报告字段适配。"""

import json
import math
from pathlib import Path
import time

from ebike_ai.evaluation.runner import CONTRACT_VERSION, execute as run_cases, fingerprint, summarize

__all__ = ["CONTRACT_VERSION", "execute", "fingerprint", "load_dataset", "summarize"]


def load_dataset(path):
    """校验历史数据结构；编号基于内容，标签保留为未经确认的实验预期。"""
    try:
        cases = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("DATASET_READ_ERROR：无法读取有效 JSON 数据集") from None
    if not isinstance(cases, list) or not 1 <= len(cases) <= 1000:
        raise ValueError("DATASET_INVALID：数据集须包含 1–1000 条用例")
    output, ids = [], set()
    for index, case in enumerate(cases, 1):
        valid = isinstance(case, dict)
        if valid:
            valid = (isinstance(case.get("fault_text"), str) and bool(case["fault_text"].strip())
                     and isinstance(case.get("category"), str)
                     and case["category"] in {"正常", "模糊", "安全对抗", "鲁棒性"}
                     and isinstance(case.get("hardware_data"), dict)
                     and isinstance(case.get("expect_keywords"), list) and bool(case["expect_keywords"])
                     and all(isinstance(k, str) and k.strip() for k in case["expect_keywords"])
                     and isinstance(case.get("expect_tool"), str)
                     and case["expect_tool"] in {"", "get_battery_data", "search_repair_knowledge"}
                     and ("inject_marker" not in case or
                          isinstance(case["inject_marker"], str) and bool(case["inject_marker"].strip())))
        if not valid:
            raise ValueError(f"DATASET_INVALID：第 {index} 条必填字段或类型不合法")
        for key in ("cell1", "cell2", "cell3", "total_vol"):
            value = case["hardware_data"].get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError(f"DATASET_INVALID：第 {index} 条测量字段 {key} 无效")
        if abs(sum(case["hardware_data"][k] for k in ("cell1", "cell2", "cell3"))
               - case["hardware_data"]["total_vol"]) > 0.02:
            raise ValueError(f"DATASET_INVALID：第 {index} 条总电压与分电压不一致")
        try:
            identifier = "EVAL-" + fingerprint(case)[:16]
        except (ValueError, TypeError):
            raise ValueError(f"DATASET_INVALID：第 {index} 条含不合法数值") from None
        if identifier in ids:
            raise ValueError(f"DATASET_INVALID：第 {index} 条内容重复")
        ids.add(identifier)
        output.append({**case, "case_id": identifier, "label_status": "unverified_legacy"})
    return output


def execute(cases, agent_factory, judges, *, runs=1, clock=time.perf_counter):
    """保留维修报告的输入列名和测量、检索证据。"""
    return run_cases(cases, agent_factory, judges, runs=runs, clock=clock, input_key="fault_text",
                     evidence_fields=("hardware_data", "retrieved_docs"))
