"""逐轮质量与性能记录；保留失败和不适用项，不依赖真实模型。"""

from collections import Counter
from hashlib import sha256
import json
import math
from dataclasses import dataclass
import time

from ebike_ai.core.failures import DiagnosisError

CONTRACT_VERSION = 1
STATUSES = ("passed", "failed", "skipped", "undetermined", "error")


def fingerprint(value):
    """规范化内容指纹，不受 JSON 缩进影响。"""
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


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


@dataclass
class Trial:
    """一轮原始执行结果，评委和计分规则由调用方选择。"""

    run: int
    answer: str
    state: dict
    duration: float


def trials(case, agent_factory, *, input_key, runs, clock=time.perf_counter, capture_errors=False):
    """每轮从工厂新建实例，计时只包含组装和执行。"""
    query = case[input_key]
    if not isinstance(query, str) or not query.strip():
        raise ValueError("用例输入必须为非空文本")
    for run in range(1, runs + 1):
        start = clock()
        try:
            answer, state = agent_factory(case).run(query)
            if not isinstance(answer, str) or not isinstance(state, dict):
                raise TypeError("执行结果必须包含文本和状态字典")
        except DiagnosisError as exc:
            answer = ""
            state = {"tool_trace": [], "iteration_count": 0, **(exc.state or {}),
                     "status": "failed", "error_code": exc.code}
        except Exception:
            if not capture_errors:
                raise
            answer, state = "", {"status": "failed", "error_code": "EVALUATION_INTERNAL_ERROR"}
        yield Trial(run, answer, state, max(0.0, clock() - start))


def execute(cases, agent_factory, judges, *, runs=1, clock=time.perf_counter,
            input_key="query", evidence_fields=()):
    """输出逐轮记录，业务适配器指定输入字段和需导出的证据。"""
    if type(runs) is not int or not 1 <= runs <= 5:
        raise ValueError("运行次数须为 1–5")
    judges = list(judges)
    if len({j.name for j in judges}) != len(judges):
        raise ValueError("评委名称不能重复")
    records = []
    for case in cases:
        for trial in trials(case, agent_factory, input_key=input_key, runs=runs, clock=clock, capture_errors=True):
            answer, state = trial.answer, trial.state
            status, error = state.get("status", "completed"), state.get("error_code")
            if status not in {"completed", "insufficient_evidence", "failed"}:
                status, error = "failed", "EVALUATION_STATE_INVALID"
            trace = state.get("tool_trace", [])
            timings = [t["elapsed"] for t in trace if type(t.get("elapsed")) in (int, float)
                       and math.isfinite(t["elapsed"]) and t["elapsed"] >= 0]
            successes = sum(t.get("success") is True for t in trace)
            results = ([{"name": j.name, "status": "skipped", "score": None,
                         "detail": "AGENT_FAILED：该轮没有可评判答案"} for j in judges]
                       if status == "failed" else [judge_result(j, case, answer, state) for j in judges])
            records.append({"case_id": case["case_id"], "run": trial.run, "category": case["category"],
                            input_key: case[input_key], "label_status": case["label_status"],
                            "status": status, "error_code": error or state.get("error_code"),
                            "answer": answer, "judges": results,
                            "metrics": {"duration_seconds": trial.duration, "tool_calls": len(trace),
                                        "tool_successes": successes, "tool_timed_calls": len(timings),
                                        "tool_elapsed_seconds": sum(timings),
                                        "tool_success_rate": successes / len(trace) if trace else None,
                                        "tool_latency_seconds": sum(timings) / len(timings) if timings else None,
                                        "max_iter_reached": error == "AGENT_ITERATION_LIMIT"},
                            "evidence": {**{key: state.get(key, "") for key in evidence_fields},
                                         "tool_trace": trace}})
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
