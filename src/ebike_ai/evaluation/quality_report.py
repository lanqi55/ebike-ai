"""可追溯报告、同口径比较与 Excel 导出，不把缺失值当成通过。"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from ebike_ai.config import PROJECT_ROOT, config
from ebike_ai.evaluation.runner import CONTRACT_VERSION, fingerprint, summarize


def source_revision():
    """代码内容指纹包含未提交 Python 改动；不导出差异或环境变量。"""
    paths = sorted((PROJECT_ROOT / "src/ebike_ai").rglob("*.py"))
    content = {p.relative_to(PROJECT_ROOT).as_posix(): p.read_text(encoding="utf-8") for p in paths}
    content["pyproject.toml"] = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT,
                                         stderr=subprocess.DEVNULL, timeout=5).decode().strip()
        dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=PROJECT_ROOT,
                                            stderr=subprocess.DEVNULL, timeout=5).strip())
    except (OSError, subprocess.SubprocessError):
        commit, dirty = None, None
    return {"commit": commit, "dirty": dirty, "source_sha256": fingerprint(content)}


def make_report(cases, records, *, mode, runs, max_iter, knowledge_version, dataset_version):
    """记录影响比较口径的配置；模型信息不包含凭据。"""
    settings = ({"model": config.llm.model, "embedding": config.embedding.model,
                 "temperature": config.llm.temperature, "max_tokens": config.llm.max_tokens,
                 "request_timeout": config.llm.request_timeout, "max_attempts": config.llm.max_attempts,
                 "retry_delay": config.llm.retry_delay, "embedding_timeout": config.embedding.request_timeout,
                 "embedding_attempts": config.embedding.max_attempts, "search_top_k": config.embedding.search_top_k}
                if mode == "live" else {"model": "fixed-contract-v1", "embedding": "fixed-vector-v1"})
    return build_report(
        cases, records, mode=mode, runs=runs, max_iter=max_iter, knowledge_version=knowledge_version,
        dataset_version=dataset_version, settings=settings, label_status="unverified_legacy",
        limitations="离线固定模型和合成来源仅验证契约；真实模式也使用测试集测量。历史标签未经维修师逐项确认，得分不是诊断准确率。延迟包含本机开销，不是容量压测。",
    )


def build_report(cases, records, *, mode, runs, max_iter, knowledge_version, dataset_version,
                 settings, label_status, limitations):
    """注入数据来源和模型配置，复用报告结构、比较及导出。"""
    return {"schema_version": CONTRACT_VERSION,
            "metadata": {"created_at": datetime.now(timezone.utc).isoformat(), "mode": mode,
                         "dataset_sha256": dataset_version, "selection_sha256": fingerprint([c["case_id"] for c in cases]),
                         "case_count": len(cases), "runs": runs, "max_iter": max_iter,
                         "knowledge_version": knowledge_version, "settings": settings, "source": source_revision(),
                         "label_status": label_status, "synthetic": mode == "offline",
                         "limitations": limitations},
            "summary": summarize(records), "records": records}


def compare_reports(previous, current):
    """拒绝混合数据、模式和配置；按用例编号、轮次、维度定位变化。"""
    keys = ("mode", "dataset_sha256", "selection_sha256", "runs", "max_iter", "knowledge_version", "settings", "label_status", "synthetic")
    try:
        if previous["schema_version"] != current["schema_version"] or current["schema_version"] != CONTRACT_VERSION:
            return {"comparable": False, "reason": "报告协议版本不同"}
        differences = [key for key in keys if previous["metadata"][key] != current["metadata"][key]]
        if previous["metadata"].get("demonstration") != current["metadata"].get("demonstration"):
            differences.append("demonstration")
        if differences:
            return {"comparable": False, "reason": "比较口径不同", "fields": differences}

        def indexed(report):
            rows = {(r["case_id"], r["run"]): r for r in report["records"]}
            if len(rows) != len(report["records"]) or len(rows) != report["metadata"]["case_count"] * report["metadata"]["runs"]:
                raise ValueError()
            return rows

        before, after = indexed(previous), indexed(current)
        if before.keys() != after.keys():
            return {"comparable": False, "reason": "用例或轮次缺失"}
        changes, regressions = [], []
        for key, row in after.items():
            old = before[key]
            old_judges = {j["name"]: j["status"] for j in old["judges"]}
            new_judges = {j["name"]: j["status"] for j in row["judges"]}
            if old_judges.keys() != new_judges.keys():
                return {"comparable": False, "reason": "评委集合不同"}
            for dimension, left, right in [("运行状态", old["status"], row["status"])] + [
                (name, old_judges[name], value) for name, value in new_judges.items()
            ]:
                if left != right:
                    change = {"case_id": key[0], "run": key[1], "dimension": dimension, "before": left, "after": right}
                    changes.append(change)
                    if left in {"passed", "completed"} and right not in {"passed", "completed"}:
                        regressions.append(change)
        old_summary, new_summary = summarize(previous["records"]), summarize(current["records"])
        rates = []
        for name, counts in new_summary["judges"].items():
            old_counts = old_summary["judges"][name]
            left, right = old_counts["pass_rate"], counts["pass_rate"]
            rates.append({"dimension": name, "before": left, "after": right,
                          "delta": right - left if left is not None and right is not None else None,
                          "before_denominator": old_counts["denominator"], "after_denominator": counts["denominator"]})
        return {"comparable": True, "changes": changes, "regressions": regressions, "quality_trend": rates,
                "previous_summary": old_summary, "current_summary": new_summary,
                "previous_source": previous["metadata"]["source"], "current_source": current["metadata"]["source"]}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {"comparable": False, "reason": "报告结构不完整或无效"}


def redact(value):
    """报告导出前递归去除已知模型凭据和 Authorization 字段。"""
    secrets = {os.environ.get("DASHSCOPE_API_KEY", ""), config.llm.api_key, config.embedding.api_key} - {""}
    if isinstance(value, str):
        for secret in sorted(secrets, key=len, reverse=True):
            value = value.replace(secret, "[REDACTED]")
        return re.sub(r"(?i)authorization[\"']?\s*[:=]\s*[^\r\n]+", "Authorization: [REDACTED]", value)
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def write_report(report, directory):
    """每次独立目录，先保存完整 JSON；Excel 失败仍可保留诊断明细。"""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    safe = redact(report)
    (directory / "report.json").write_text(json.dumps(safe, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    workbook = Workbook()
    workbook.remove(workbook.active)

    def sheet(name, rows):
        page = workbook.create_sheet(name)
        if not rows:
            page.append(["无记录"])
            return
        columns = list(rows[0])
        page.append(columns)
        for row in rows:
            values = []
            for column in columns:
                value = row.get(column)
                if isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False, allow_nan=False)
                if isinstance(value, str):
                    value = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f]", "", value)
                    if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
                        value = "'" + value
                    value = value[:32740] + "…见JSON完整明细" if len(value) > 32767 else value
                values.append(value)
            page.append(values)
        page.freeze_panes = "A2"
        page.auto_filter.ref = page.dimensions
        for cell in page[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="244062")
        for cells in page.columns:
            page.column_dimensions[cells[0].column_letter].width = 24

    sheet("元信息", [{"字段": k, "值": v} for k, v in safe["metadata"].items()])
    sheet("汇总", [{"字段": k, "值": v} for k, v in safe["summary"].items()])
    sheet("逐轮结果", [{k: v for k, v in r.items() if k not in {"judges", "evidence"}} for r in safe["records"]])
    sheet("评委明细", [{"case_id": r["case_id"], "run": r["run"], **j} for r in safe["records"] for j in r["judges"]])
    sheet("证据", [{"case_id": r["case_id"], "run": r["run"], **r["evidence"]} for r in safe["records"]])
    sheet("待核查", safe["summary"]["attention"])
    sheet("版本比较", [{"字段": k, "值": v} for k, v in safe.get("comparison", {}).items()])
    workbook.save(directory / "report.xlsx")
    return directory
