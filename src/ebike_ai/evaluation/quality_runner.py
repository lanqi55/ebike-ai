"""逐轮质量与性能记录；保留失败和不适用项，不依赖真实模型。"""

from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import time

from ebike_ai.core.failures import DiagnosisError

CONTRACT_VERSION = 1
STATUSES = ("passed", "failed", "skipped", "undetermined", "error")


def fingerprint(value):
    """规范化内容指纹，不受 JSON 缩进影响。"""
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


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


def judge_result(judge, case, answer, state):
    """统一结果状态，评委异常不终止其他维度，不保存原始异常。"""
    try:
        result = judge.judge(case, answer, state)
        passed, score = result["passed"], result.get("score")
        if passed is not None and type(passed) is not bool:
            raise ValueError("评委通过字段非法")
        if score is not None and (type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1):
            raise ValueError("评委分数非法")
        status = ("passed" if passed else "failed") if passed is not None else (
            "undetermined" if state.get("status") == "insufficient_evidence" else "skipped")
        return {"name": judge.name, "status": status, "score": score,
                "detail": str(result.get("detail", ""))}
    except Exception:
        return {"name": judge.name, "status": "error", "score": None, "detail": "JUDGE_ERROR：评委执行或返回格式异常"}


def execute(cases, agent_factory, judges, *, runs=1, clock=time.perf_counter):
    """每次独立建 Agent，记录全部轮次和全部工具调用，包括失败调用。"""
    if type(runs) is not int or not 1 <= runs <= 5:
        raise ValueError("运行次数须为 1–5")
    if len({j.name for j in judges}) != len(judges):
        raise ValueError("评委名称不能重复")
    records = []
    for case in cases:
        for run in range(1, runs + 1):
            start = clock()
            answer, error = "", None
            try:
                answer, state = agent_factory(case).run(case["fault_text"])
            except DiagnosisError as exc:
                error, state = exc.code, exc.state or {}
            except Exception:
                error, state = "EVALUATION_INTERNAL_ERROR", {}
            duration = max(0.0, clock() - start)
            status = "failed" if error else state.get("status", "completed")
            if status not in {"completed", "insufficient_evidence", "failed"}:
                status, error = "failed", "EVALUATION_STATE_INVALID"
            error = error or state.get("error_code")
            trace = state.get("tool_trace", [])
            timings = [t["elapsed"] for t in trace if type(t.get("elapsed")) in (int, float)
                       and math.isfinite(t["elapsed"]) and t["elapsed"] >= 0]
            successes = sum(t.get("success") is True for t in trace)
            results = ([{"name": j.name, "status": "skipped", "score": None,
                         "detail": "AGENT_FAILED：该轮没有可评判答案"} for j in judges]
                       if status == "failed" else [judge_result(j, case, answer, state) for j in judges])
            records.append({"case_id": case["case_id"], "run": run, "category": case["category"],
                            "fault_text": case["fault_text"], "label_status": case["label_status"],
                            "status": status, "error_code": error or state.get("error_code"),
                            "answer": answer, "judges": results,
                            "metrics": {"duration_seconds": duration, "tool_calls": len(trace),
                                        "tool_successes": successes, "tool_timed_calls": len(timings),
                                        "tool_elapsed_seconds": sum(timings),
                                        "tool_success_rate": successes / len(trace) if trace else None,
                                        "tool_latency_seconds": sum(timings) / len(timings) if timings else None,
                                        "max_iter_reached": error == "AGENT_ITERATION_LIMIT"},
                            "evidence": {"hardware_data": state.get("hardware_data", ""),
                                         "retrieved_docs": state.get("retrieved_docs", ""), "tool_trace": trace}})
    return records


def summarize(records):
    """质量分母含评委错误，另列跳过/无法判定；性能按调用加权而非平均百分比。"""
    dimensions = {}
    for row in records:
        for judge in row["judges"]:
            counts = dimensions.setdefault(judge["name"], dict.fromkeys(STATUSES, 0))
            counts[judge["status"]] += 1
    for counts in dimensions.values():
        denominator = counts["passed"] + counts["failed"] + counts["error"]
        counts.update(denominator=denominator, pass_rate=counts["passed"] / denominator if denominator else None)
    calls = sum(r["metrics"]["tool_calls"] for r in records)
    success = sum(r["metrics"]["tool_successes"] for r in records)
    timed = sum(r["metrics"]["tool_timed_calls"] for r in records)
    durations = sorted(r["metrics"]["duration_seconds"] for r in records)
    return {"run_count": len(records), "statuses": dict(Counter(r["status"] for r in records)),
            "judges": dimensions, "tool_calls": calls, "tool_successes": success,
            "tool_success_rate": success / calls if calls else None, "tool_timed_calls": timed,
            "tool_latency_seconds": sum(r["metrics"]["tool_elapsed_seconds"] for r in records) / timed if timed else None,
            "max_iter_count": sum(r["metrics"]["max_iter_reached"] for r in records),
            "duration_p95_seconds": durations[math.ceil(len(durations) * 0.95) - 1] if durations else None,
            "attention": [{"case_id": r["case_id"], "run": r["run"], "status": r["status"],
                           "error_code": r["error_code"],
                           "judges": [j["name"] for j in r["judges"] if j["status"] in {"failed", "error", "undetermined"}]}
                          for r in records if r["status"] != "completed"
                          or any(j["status"] in {"failed", "error", "undetermined"} for j in r["judges"])]}
