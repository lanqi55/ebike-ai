"""第六周统一评测命令：默认离线，真实服务必须双重显式开启。"""

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from ebike_ai.config import PROJECT_ROOT
from ebike_ai.evaluation.quality_adapters import adapters
from ebike_ai.evaluation.quality_report import compare_reports, make_report, write_report
from ebike_ai.evaluation.quality_runner import execute, fingerprint, load_dataset


def main(argv=None):
    """参数或基础设施失败返回 2；可选质量门禁失败返回 1，均不静默降级。"""
    parser = argparse.ArgumentParser(description="质量报告：默认离线契约，非诊断准确率")
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--allow-live", action="store_true", help="明确允许模型及 Embedding 费用")
    parser.add_argument("--dataset", type=Path, default=Path(__file__).with_name("test_cases.json"))
    parser.add_argument("--runs", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--max-iter", type=int, choices=range(1, 11), default=4)
    parser.add_argument("--limit", type=int, default=32)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "reports/week6/runs")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--fail-on-quality", action="store_true", help="质量失败、评委错误、证据不足或回归均返回 1")
    args = parser.parse_args(argv)
    if args.limit < 1 or args.limit > 1000:
        parser.error("--limit 须为 1–1000")
    if (args.mode == "live") != args.allow_live:
        parser.error("真实模式须同时指定 --mode live --allow-live；离线模式不能带 --allow-live")
    destination = args.output / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8])
    try:
        cases = load_dataset(args.dataset)
        dataset_version = fingerprint(cases)
        selected = cases[:args.limit]
        previous = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
        # 离线模式的防线：既不用真实客户端，也阻止意外 socket 连接。
        with (patch("socket.socket.connect", side_effect=RuntimeError("离线模式禁止联网"))
              if args.mode == "offline" else nullcontext()):
            factory, judges, knowledge_version = adapters(args.mode, args.max_iter)
            records = execute(selected, factory, judges, runs=args.runs)
        report = make_report(selected, records, mode=args.mode, runs=args.runs, max_iter=args.max_iter,
                             knowledge_version=knowledge_version, dataset_version=dataset_version)
        if previous is not None:
            report["comparison"] = compare_reports(previous, report)
        write_report(report, destination)
    except ValueError as exc:
        # 仅显示本地预检的固定消息，不显示 SDK 或文件系统原始异常。
        message = str(exc)
        if message.startswith(("DATASET_", "LIVE_")):
            print(message)
        else:
            print("REPORT_INVALID：输入、基线或报告数据不合法")
        return 2
    except Exception:
        print("REPORT_FAILED：执行或报告生成失败，请检查配置与输出目录；若 JSON 已生成可用于排查")
        return 2
    print(f"模式：{args.mode}；用例：{len(selected)}；轮次记录：{len(records)}；待核查：{len(report['summary']['attention'])}")
    print(f"报告目录：{destination}")
    print(report["metadata"]["limitations"])
    if report.get("comparison", {}).get("comparable") is False:
        print("基线不可比较；原因已保存到报告。")
        return 2
    if any(r["status"] == "failed" or any(j["status"] == "error" for j in r["judges"]) for r in records):
        return 1
    if args.fail_on_quality and (report["summary"]["attention"] or report.get("comparison", {}).get("regressions")):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
