"""回归 Windows 启动器遗漏子进程的资源计量错误及压测目标保护。"""

from types import SimpleNamespace
from unittest.mock import Mock
import os
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.performance.load import verify_offline_target
from scripts.performance.resources import ProcessTreeSampler


pytestmark = pytest.mark.unit


def test_offline_lab_import_does_not_load_real_model_or_vector_stack():
    """独立解释器验证启动隔离，不受同一 pytest 进程已导入的模块影响。"""
    env = os.environ.copy()
    env.pop('DASHSCOPE_API_KEY', None)
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c',
        'import sys; import scripts.demo.workshop; '
        'assert "ebike_ai.diagnosis.agent_factory" not in sys.modules; '
        'assert "chromadb" not in sys.modules; '
        'assert "langchain_chroma" not in sys.modules'],
        cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, timeout=30)
    assert result.returncode == 0, '离线模块必须独立导入且不加载真实模型栈'


def process(pid, *, cpu, rss, threads, children=()):
    return SimpleNamespace(pid=pid, create_time=lambda: 100 + pid,
                           cpu_percent=Mock(return_value=cpu), memory_info=lambda: SimpleNamespace(rss=rss * 1024**2),
                           num_threads=lambda: threads, children=lambda **kwargs: list(children))


def test_launcher_resources_include_real_interpreter_and_keep_cpu_history():
    child = process(22, cpu=80, rss=500, threads=18)
    root = process(11, cpu=0, rss=5, threads=3, children=[child])
    sampler = ProcessTreeSampler(root)
    sampler.sample()
    # 枚举返回新对象时仍须用原对象保持 CPU 差值基线。
    root.children = lambda **kwargs: [process(22, cpu=0, rss=500, threads=18)]
    row = sampler.sample()
    assert row['cpu_percent'] == 80
    assert row['rss_mb'] == 505
    assert row['threads'] == 21
    assert row['pids'] == [11, 22] and row['process_count'] == 2
    assert child.cpu_percent.call_count == 2


def test_terminated_child_does_not_turn_missing_observation_into_a_zero_measurement():
    child = process(22, cpu=80, rss=500, threads=18)
    child.memory_info = Mock(side_effect=ProcessLookupError())
    sampler = ProcessTreeSampler(process(11, cpu=0, rss=5, threads=3, children=[child]))
    row = sampler.sample()
    assert row['pids'] == [11] and row['unavailable_pids'] == [22]
    assert row['cpu_percent'] == 0 and row['rss_mb'] == 5


@pytest.mark.parametrize('host', ['http://example.com', 'https://127.0.0.1', 'http://127.0.0.1.example.com'])
def test_external_target_stops_before_any_http_request(host):
    fetch = Mock()
    with pytest.raises(SystemExit):
        verify_offline_target(host, fetch)
    fetch.assert_not_called()


@pytest.mark.parametrize('info', [{'mode': 'live'}, {'mode': 'offline', 'database': 'mysql'}, {}])
def test_wrong_service_cannot_start_load(info):
    response = Mock()
    response.json.return_value = info
    with pytest.raises(SystemExit):
        verify_offline_target('http://127.0.0.1:18007', Mock(return_value=response))


def test_local_explicit_test_double_can_start_load():
    response = Mock()
    response.json.return_value = {'mode': 'offline', 'database': 'sqlite-test-double'}
    verify_offline_target('http://127.0.0.1:18007', Mock(return_value=response))
