"""逐级启动独立离线服务，采集 Locust 指标和资源占用；结束后关闭自有进程。"""

import argparse
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from uuid import uuid4

import requests

from scripts.performance.resources import ProcessTreeSampler


ROOT = Path(__file__).resolve().parents[2]


def stop(process):
    """只停止本次 Popen 的进程树，避免 Windows 启动器退出后遗留解释器。"""
    if process is not None and process.poll() is None:
        import psutil
        try:
            root = psutil.Process(process.pid)
            children = root.children(recursive=True)
        except psutil.NoSuchProcess:
            children = []
        for child in reversed(children):
            try:
                child.terminate()
            except psutil.NoSuchProcess:
                pass
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        _, alive = psutil.wait_procs(children, timeout=5)
        for child in alive:
            try:
                child.kill()
            except psutil.NoSuchProcess:
                pass
        _, survivors = psutil.wait_procs(alive, timeout=5)
        if survivors:
            raise RuntimeError('实验子进程未能退出，请按报告核查')


def verify_offline_target(host, fetch=requests.get):
    """在发起负载前确认本机替身；SystemExit 不会被 Locust 事件异常处理吞掉。"""
    parsed = urlparse(host)
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost'):
        raise SystemExit('只允许本机 HTTP 演练地址')
    try:
        response = fetch(host.rstrip('/') + '/lab-info', timeout=5)
        response.raise_for_status()
        info = response.json()
        valid = info.get('mode') == 'offline' and info.get('database') == 'sqlite-test-double'
    except Exception:
        valid = False
    if not valid:
        raise SystemExit('拒绝对未确认的离线替身发起负载')


def run_level(folder, workload, users, seconds, delay):
    import psutil
    folder.mkdir(parents=True)
    env = os.environ.copy()
    env.pop('DASHSCOPE_API_KEY', None)
    env.pop('PYTEST_ADDOPTS', None)
    for key in list(env):
        if key.startswith('EBIKE_DB_'):
            del env[key]
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'
    env['EBIKE_LOAD_SUMMARY'] = str(folder / 'metrics.json')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    host = f'http://127.0.0.1:{port}'
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    server = load = None
    samples = []
    with TemporaryDirectory(prefix='ebike-load-') as temporary, \
            (folder / 'server.log').open('w', encoding='utf-8') as server_log, \
            (folder / 'locust.log').open('w', encoding='utf-8') as load_log:
        try:
            server = subprocess.Popen([sys.executable, '-m', 'scripts.demo.workshop', '--port', str(port), '--delay', str(delay),
                                       '--database-path', str(Path(temporary) / 'lab.sqlite')],
                                      cwd=ROOT, env=env, stdout=server_log, stderr=subprocess.STDOUT, creationflags=flags)
            deadline = time.monotonic() + 45
            while True:
                if server.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('离线服务启动失败，查看 server.log')
                try:
                    if requests.get(host + '/lab-info', timeout=1).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(.2)
            load = subprocess.Popen([sys.executable, '-m', 'locust', '-f', str(ROOT / 'scripts/performance/workloads.py'),
                workload, '--headless', '--host', host, '-u', str(users), '-r', str(max(1, users)),
                '--run-time', f'{seconds}s', '--stop-timeout', '10', '--only-summary',
                '--csv', str(folder / 'locust'), '--html', str(folder / 'locust.html')],
                cwd=ROOT, env=env, stdout=load_log, stderr=subprocess.STDOUT, creationflags=flags)
            monitored = {name: ProcessTreeSampler(psutil.Process(pid), (psutil.NoSuchProcess, psutil.AccessDenied))
                         for name, pid in (('server', server.pid), ('load_generator', load.pid))}
            for sampler in monitored.values():
                sampler.sample()
            started = time.monotonic()
            while load.poll() is None:
                if time.monotonic() - started > seconds + 75:
                    raise RuntimeError('压测超时，已停止自有进程')
                sample = {'elapsed': round(time.monotonic() - started, 2)}
                for name, sampler in monitored.items():
                    sample[name] = sampler.sample()
                samples.append(sample)
                time.sleep(.5)
            code = load.returncode
        finally:
            stop(load)
            stop(server)
    (folder / 'resources.json').write_text(json.dumps(samples, indent=2), encoding='utf-8')
    metrics_path = folder / 'metrics.json'
    if not metrics_path.exists():
        raise RuntimeError('Locust 未生成指标，查看 locust.log')
    metrics = json.loads(metrics_path.read_text(encoding='utf-8'))
    if not metrics.get('total', {}).get('requests'):
        raise RuntimeError('压测没有请求样本，不能记为通过')
    return {'workload': workload, 'users': users, 'seconds': seconds, 'fake_delay_seconds': delay,
            'exit_code': code, **metrics,
            'resource_peaks': {name: {
                key: max((sample.get(name, {}).get(key, 0) for sample in samples), default=0)
                for key in ('cpu_percent', 'rss_mb', 'threads', 'process_count')} for name in ('server', 'load_generator')}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--levels', nargs='+', type=int, default=[1, 5, 20])
    parser.add_argument('--seconds', type=int, default=30)
    parser.add_argument('--delay', type=float, default=.2)
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/week7/load')
    args = parser.parse_args()
    if any(not 1 <= n <= 100 for n in args.levels) or not 5 <= args.seconds <= 600 or not 0 <= args.delay <= 5:
        parser.error('用户数 1–100，持续时间 5–600 秒，假模型延迟 0–5 秒')
    run = args.output.resolve() / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid4().hex[:8])
    run.mkdir(parents=True)
    metadata = {'mode': 'offline-sqlite', 'python': platform.python_version(), 'platform': platform.platform(),
                'logical_cpus': os.cpu_count(), 'levels': args.levels, 'seconds': args.seconds,
                'resource_scope': 'process-tree-v1', 'status': 'running',
                'results': [], 'limitation': '每级使用新数据库；单进程服务；统计含升压和准备；不是 MySQL 或付费模型容量'}
    try:
        metadata['commit'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        metadata['worktree_dirty'] = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip())
        metadata['source_sha256'] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                                   for name in ('scripts/demo/workshop.py', 'scripts/performance/load.py', 'scripts/performance/workloads.py',
                                                'scripts/performance/resources.py', 'src/ebike_ai/services/workshop.py')}
        for workload in ('OrdersUser', 'DiagnosisUser'):
            for users in args.levels:
                result = run_level(run / f'{workload}-{users}', workload, users, args.seconds, args.delay)
                metadata['results'].append(result)
                (run / 'report.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
                print(json.dumps({'workload': workload, 'users': users, **result['total']}, ensure_ascii=False), flush=True)
    except Exception as exc:
        metadata['status'] = 'incomplete'
        metadata['failure_type'] = type(exc).__name__
        (run / 'report.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'实验未完整完成：{type(exc).__name__}；报告：{run / "report.json"}。不打印原始异常。', file=sys.stderr)
        return 2
    metadata['status'] = 'completed' if not any(result['exit_code'] for result in metadata['results']) else 'failed'
    (run / 'report.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    print(str(run / 'report.json'))
    return 1 if any(result['exit_code'] for result in metadata['results']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
