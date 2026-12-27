"""本机离线演练替身；SQLite 只供测试，不是生产数据库或 MySQL 验证。"""

from contextlib import closing
import argparse
import json
import re
import sqlite3
import threading
import time
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pymysql
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from ebike_ai.core.failures import DiagnosisError
from ebike_ai.services.work_order import WorkOrderService
from ebike_ai.services.workshop import WorkshopService
from ebike_ai.routers.work_order import get_work_order_service, router as orders_router
from ebike_ai.routers.workshop import get_workshop_service, router as workshop_router


ROOT = Path(__file__).resolve().parents[2]


class Cursor:
    """适配占位符和驱动行格式；不模拟 MySQL 锁、隔离或提交协议。"""
    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cursor.close()

    def execute(self, sql, values=()):
        try:
            self.cursor.execute(sql.replace('%s', '?').replace(' FOR UPDATE', ''),
                                tuple(str(v) if isinstance(v, Decimal) else v for v in values))
        except sqlite3.IntegrityError as exc:
            if 'UNIQUE constraint failed: work_order.work_order_no' in str(exc):
                raise pymysql.IntegrityError(1062, '合成重复编号') from None
            raise

    @property
    def lastrowid(self):
        return self.cursor.lastrowid

    def fetchone(self):
        row = self.cursor.fetchone()
        return dict(row) if row is not None else None

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]


class Connection:
    def __init__(self, lab):
        self.lab = lab
        lab.lock.acquire()
        try:
            self.raw = sqlite3.connect(lab.path, check_same_thread=False)
            self.raw.row_factory = sqlite3.Row
            self.raw.create_function('CHAR_LENGTH', 1, len)
            self.raw.execute('PRAGMA foreign_keys=ON')
            lab.active_connections += 1
        except BaseException:
            lab.lock.release()
            raise

    def cursor(self):
        return Cursor(self.raw.cursor())

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        try:
            self.raw.close()
        finally:
            self.lab.active_connections -= 1
            self.lab.lock.release()


class OfflineLab:
    """默认使用独立数据库，显式开启后允许复用演示数据库。"""

    def __init__(self, path, *, fail=False, delay=0, reuse=False):
        self.path = str(path)
        self.lock = threading.RLock()
        self.active_connections = 0
        self.calls = 0
        self.fail = fail
        self.delay = delay

        # 检查已有数据库是否允许复用
        if Path(path).exists():
            if not reuse:
                raise ValueError('演练数据库必须是不存在的新路径')

            # 只读检查数据库标识，避免误用其他数据库
            uri = Path(path).resolve().as_uri() + '?mode=ro'
            with closing(sqlite3.connect(uri, uri=True)) as db:
                if db.execute('PRAGMA application_id').fetchone()[0] != 0x4542494B:
                    raise ValueError('无法识别演示库，拒绝复用')
            return

        with sqlite3.connect(path) as db:
            db.create_function('CHAR_LENGTH', 1, len)
            db.executescript('''
                CREATE TABLE vehicle (id INTEGER PRIMARY KEY, vehicle_code TEXT UNIQUE, brand TEXT, model TEXT,
                    notes TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE battery (id INTEGER PRIMARY KEY, vehicle_id INTEGER);
                CREATE TABLE work_order (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, work_order_no TEXT UNIQUE,
                    vehicle_id INTEGER NOT NULL REFERENCES vehicle(id), battery_id INTEGER,
                    reported_symptom TEXT, report_source TEXT, report_source_note TEXT,
                    status TEXT, received_at TEXT, notes TEXT, completion_outcome TEXT,
                    completed_at TEXT, cancel_reason TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
                INSERT INTO vehicle (id,vehicle_code,brand,model) VALUES (1,'DEMO-001','演练车辆','非真实业务数据');
            ''')
            sql = (ROOT / 'sql/week7/01_workshop.sql').read_text(encoding='utf-8')
            sql = re.sub(r'^--.*$|^SET .*?;', '', sql, flags=re.M)
            sql = sql.replace('BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY', 'INTEGER PRIMARY KEY AUTOINCREMENT')
            sql = sql.replace('BIGINT UNSIGNED', 'INTEGER')
            sql = re.sub(r' CHARACTER SET ascii(?: COLLATE ascii_bin)?', '', sql)
            sql = sql.replace(' ON UPDATE CURRENT_TIMESTAMP(6)', '').replace('CURRENT_TIMESTAMP(6)', 'CURRENT_TIMESTAMP')
            sql = sql.replace(' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_as_cs', '')
            db.executescript(sql)

            # 为持久化演示数据库设置专用标识
            if reuse:
                db.execute('PRAGMA application_id = 0x4542494B')

    def connect(self):
        return Connection(self)

    def runner(self, symptom, snapshot):
        self.calls += 1
        time.sleep(self.delay)
        if self.fail:
            raise DiagnosisError('MODEL_TIMEOUT')
        return ('离线合成建议：证据不足，请维修师复检；这不是真实模型诊断。', {
            'mode': 'offline', 'measurements': snapshot, 'tool_trace': [],
            'status': 'insufficient_evidence', 'simulated_delay_seconds': self.delay,
        })

    def service(self):
        return WorkshopService(self.connect, self.runner, model_name='fake-week7')


def create_app(lab, *, static=True):
    """只公开工作台路由，不提供旧的付费评测入口。"""
    app = FastAPI(title='第七周离线演练：SQLite 替身 + 假模型')
    app.include_router(orders_router)
    app.include_router(workshop_router)
    app.dependency_overrides[get_work_order_service] = lambda: WorkOrderService(lab.connect)
    app.dependency_overrides[get_workshop_service] = lab.service

    @app.get('/lab-info')
    def info():
        return {'mode': 'offline', 'database': 'sqlite-test-double', 'model': 'fake-week7',
                'delay': lab.delay, 'failure': lab.fail}

    if static:
        build = ROOT / 'frontend/dist'
        if not (build / 'index.html').exists():
            raise ValueError('请先构建 frontend/dist')
        app.mount('/', StaticFiles(directory=build, html=True), name='frontend')
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18007)
    parser.add_argument('--delay', type=float, default=0.1)
    parser.add_argument('--fail', action='store_true')
    parser.add_argument('--database-path', type=Path, help='仅供实验父进程管理的新临时文件，已有文件拒绝覆盖')
    args = parser.parse_args()
    if not 0 <= args.delay <= 30:
        parser.error('演练延迟必须在 0 到 30 秒之间')
    import uvicorn
    if args.database_path is not None:
        lab = OfflineLab(args.database_path, fail=args.fail, delay=args.delay)
        uvicorn.run(create_app(lab), host='127.0.0.1', port=args.port, log_level='warning')
        return
    with TemporaryDirectory(prefix='ebike-week7-') as directory:
        lab = OfflineLab(Path(directory) / 'lab.sqlite', fail=args.fail, delay=args.delay)
        uvicorn.run(create_app(lab), host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
