"""浏览器演练与真实库 E2E 分开标记；默认不启动浏览器，不调用真实模型。"""

import json
import os
import socket
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
import requests
import uvicorn
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from ebike_ai.core.failures import DiagnosisError
from ebike_ai.services.work_order import WorkOrderService
from ebike_ai.services.workshop import WorkshopService
from ebike_ai.routers.work_order import get_work_order_service, router as orders_router
from ebike_ai.routers.workshop import get_workshop_service, router as workshop_router
from scripts.demo.workshop import OfflineLab, ROOT, create_app
from tests.fixtures.workshop_mysql import cleanup_workshop, fake_runner, preflight_workshop


pytestmark = [pytest.mark.integration, pytest.mark.e2e]


@pytest.fixture(params=['offline', pytest.param('mysql', marks=pytest.mark.db)])
def browser_case(request, tmp_path):
    if not request.config.getoption('--run-e2e'):
        pytest.skip('需要 --run-e2e')
    if not (ROOT / 'frontend/dist/index.html').exists():
        pytest.fail('请先执行 frontend 的 npm ci 和 npm run build')
    real = request.param == 'mysql'
    lab = None
    if real:
        if not request.config.getoption('--run-db'):
            pytest.skip('真实数据库 E2E 需要 --run-db')
        lab = request.getfixturevalue('work_order_lab')
        preflight_workshop(lab)
        fields = lab.order(notes=None, reported_symptom='灯不亮，仍可骑行')
        app = FastAPI()
        app.include_router(orders_router)
        app.include_router(workshop_router)
        app.dependency_overrides[get_work_order_service] = lambda: WorkOrderService(lab.connect)
        state = {'fail': False}
        def runner(*args):
            if state['fail']:
                raise DiagnosisError('MODEL_TIMEOUT')
            return fake_runner(*args)
        app.dependency_overrides[get_workshop_service] = lambda: WorkshopService(lab.connect, runner, model_name='fake-e2e')
        app.mount('/', StaticFiles(directory=ROOT / 'frontend/dist', html=True))
        vehicle_id, number = fields['vehicle_id'], fields['work_order_no']
    else:
        lab = OfflineLab(tmp_path / 'e2e.sqlite')
        app = create_app(lab)
        state = lab
        vehicle_id, number = 1, 'E2E-' + uuid4().hex[:20]
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.05)
        assert server.started, '本机 E2E 服务未启动'
        yield {'url': f'http://127.0.0.1:{port}', 'number': number, 'vehicle': vehicle_id,
               'lab': lab, 'state': state, 'real': real}
    finally:
        server.should_exit = True
        thread.join(10)
        sock.close()
        if real:
            cleanup_workshop(lab)


@pytest.fixture
def browser(request):
    if not request.config.getoption('--run-e2e'):
        pytest.skip('需要 --run-e2e')
    from selenium import webdriver
    browser_name = os.environ.get('EBIKE_BROWSER', 'edge' if os.name == 'nt' else 'chrome')
    if browser_name == 'edge':
        options = webdriver.EdgeOptions()
        constructor = webdriver.Edge
    else:
        options = webdriver.ChromeOptions()
        constructor = webdriver.Chrome
    options.add_argument('--headless=new')
    options.add_argument('--window-size=1440,1100')
    options.add_argument('--disable-gpu')
    options.add_argument('--no-sandbox')
    driver = constructor(options=options)
    driver.set_page_load_timeout(20)
    artifact = ROOT / 'reports/week7/e2e' / (request.node.name.replace('[', '-').replace(']', '') + '-' + uuid4().hex[:8])
    artifact.mkdir(parents=True)
    try:
        yield driver
    finally:
        # 每例保留终态截图和浏览器日志；失败时不只留下断言文本。
        try:
            driver.save_screenshot(str(artifact / 'page.png'))
            (artifact / 'page.html').write_text(driver.page_source, encoding='utf-8')
            try:
                logs = driver.get_log('browser')
            except Exception:
                logs = [{'message': '当前驱动不支持浏览器日志'}]
            (artifact / 'browser.json').write_text(json.dumps(logs, ensure_ascii=False, indent=2), encoding='utf-8')
        finally:
            driver.quit()


def find(driver, name):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    return WebDriverWait(driver, 15).until(EC.element_to_be_clickable((By.CSS_SELECTOR, f'[data-testid="{name}"]')))


def wait(driver, condition):
    from selenium.webdriver.support.ui import WebDriverWait
    return WebDriverWait(driver, 15).until(condition)


def create_order(driver, case):
    from selenium.webdriver.support.ui import Select
    driver.get(case['url'])
    find(driver, 'new-order').click()
    find(driver, 'order-number').send_keys(case['number'])
    wait(driver, lambda d: len(find(d, 'vehicle').find_elements('tag name', 'option')) > 1)
    Select(find(driver, 'vehicle')).select_by_value(str(case['vehicle']))
    find(driver, 'symptom').send_keys('灯不亮，仍可骑行')
    find(driver, 'save-order').click()
    wait(driver, lambda d: find(d, 'active-order').text == case['number'])
    response = requests.get(case['url'] + '/work-orders/by-number/' + case['number'], timeout=5)
    response.raise_for_status()
    oid = response.json()['id']
    if case['real']:
        case['lab'].remember_order_id(oid)
    return oid


def test_e2e_measure_diagnose_correct_and_refresh(browser, browser_case):
    from selenium.webdriver.support.ui import Select
    case = browser_case
    oid = create_order(browser, case)
    find(browser, 'target').send_keys('转换器输出')
    find(browser, 'reading').send_keys('12')
    Select(find(browser, 'measurement-source')).select_by_value('SIMULATOR')
    find(browser, 'save-measurement').click()
    find(browser, 'measurement-check').click()
    find(browser, 'diagnose').click()
    find(browser, 'diagnosis-answer')
    Select(find(browser, 'review-decision')).select_by_value('CORRECTED')
    find(browser, 'review-note').send_keys('合成演练核对')
    find(browser, 'replacement').send_keys('人工练习判断，待实车复检')
    find(browser, 'save-review').click()
    find(browser, 'review-saved')
    browser.refresh()
    find(browser, 'review-saved')
    history = requests.get(case['url'] + f'/work-orders/{oid}/diagnoses', timeout=5).json()['items']
    assert len(history) == 2 and history[1]['review']['decision'] == 'CORRECTED'
    assert history[1]['evidence_json'][0]['source_type'] == 'SIMULATOR'


def test_e2e_required_input_and_duplicate_order(browser, browser_case):
    from selenium.webdriver.support.ui import Select
    case = browser_case
    create_order(browser, case)
    find(browser, 'new-order').click()
    find(browser, 'save-order').click()
    assert not browser.execute_script('return document.querySelector(".create-form").checkValidity()')
    find(browser, 'order-number').send_keys(case['number'])
    Select(find(browser, 'vehicle')).select_by_value(str(case['vehicle']))
    find(browser, 'symptom').send_keys('不得覆盖原现象')
    find(browser, 'save-order').click()
    wait(browser, lambda d: '工单编号已存在' in d.find_element('tag name', 'body').text)
    row = requests.get(case['url'] + '/work-orders/by-number/' + case['number'], timeout=5).json()
    assert row['reported_symptom'] == '灯不亮，仍可骑行'


def test_e2e_diagnosis_failure_is_visible_and_saved(browser, browser_case):
    case = browser_case
    if case['real']:
        case['state']['fail'] = True
    else:
        case['lab'].fail = True
    oid = create_order(browser, case)
    find(browser, 'diagnose').click()
    wait(browser, lambda d: 'MODEL_TIMEOUT' in d.find_element('tag name', 'body').text)
    assert not browser.find_elements('css selector', '[data-testid="save-review"]')
    row = requests.get(case['url'] + f'/work-orders/{oid}/diagnoses', timeout=5).json()['items'][0]
    assert row['execution_status'] == 'FAILED'
