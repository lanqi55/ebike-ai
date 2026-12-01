"""验证评测模块导入无执行副作用，显式入口仍连接原有流程。"""

import importlib
import os
import subprocess
import sys
from unittest.mock import Mock

import pytest

pytestmark = pytest.mark.unit


def test_import_does_not_read_cases_create_models_evaluate_or_write_report():
    code = '''
import builtins
import importlib
import socket
import pandas as pd
from langchain_community.chat_models import ChatTongyi

evaluation = importlib.import_module("ebike_ai.evaluation.evaluate")

def forbidden(*args, **kwargs):
    raise AssertionError("导入评测模块不应触发执行副作用")

original_open = builtins.open
def guarded_open(file, *args, **kwargs):
    if str(file).endswith("test_cases.json"):
        forbidden()
    return original_open(file, *args, **kwargs)

builtins.open = guarded_open
socket.socket.connect = forbidden
ChatTongyi.__init__ = forbidden
evaluation.evaluate = forbidden
pd.DataFrame.to_excel = forbidden
importlib.import_module("ebike_ai.evaluation.run_evaluation")
'''
    env = os.environ.copy()
    env.pop("DASHSCOPE_API_KEY", None)
    env.pop("PYTEST_ADDOPTS", None)
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_main_connects_dataset_models_evaluation_and_report_with_fakes(monkeypatch):
    module = importlib.import_module("ebike_ai.evaluation.run_evaluation")
    cases = [{"fault_text": "测试甲"}, {"fault_text": "测试乙"}]
    llm, judge_llm = object(), object()
    model_factory = Mock(side_effect=[llm, judge_llm])
    rows = [{"fault_text": "测试甲", "failure_count": 0}]
    evaluate = Mock(return_value=rows)
    frame = Mock()
    dataframe = Mock(return_value=frame)
    monkeypatch.setattr(module.json, "load", lambda stream: cases)
    monkeypatch.setattr(module, "ChatTongyi", model_factory)
    monkeypatch.setattr(module, "evaluate", evaluate)
    monkeypatch.setattr(module.pd, "DataFrame", dataframe)
    monkeypatch.setattr(module.config.llm, "api_key", "")

    module.main()

    assert model_factory.call_count == 2
    evaluate.assert_called_once_with(cases, llm, judge_llm, runs=3)
    dataframe.assert_called_once_with(rows)
    frame.to_excel.assert_called_once_with(
        module.Path(module.__file__).parent / "report.xlsx", index=False,
    )
