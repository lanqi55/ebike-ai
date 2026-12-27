"""显式执行本机基础服务的只读检查和空输入验证。"""

import requests


def test_basic_api():
    url = "http://127.0.0.1:8000"
    assert requests.get(f"{url}/health", timeout=5).status_code == 200
    response = requests.post(f"{url}/diagnose", json={"fault_text": ""}, timeout=5)
    assert response.status_code == 422
