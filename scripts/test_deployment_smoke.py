import re

import requests


BASE_URL = "http://127.0.0.1:18053"


def test_work_order_exists():
    response = requests.get(
        f"{BASE_URL}/work-orders/by-number/DAY52-002",
        timeout=5
    )

    assert response.status_code == 200
    assert response.json()["work_order_no"] == "DAY52-002"
    assert response.json()["status"] == "RECEIVED"


def test_work_order_not_found():
    response = requests.get(
        f"{BASE_URL}/work-orders/by-number/DAY53-MISSING",
        timeout=5
    )

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "WORK_ORDER_NOT_FOUND"


def test_homepage():
    response = requests.get(
        BASE_URL,
        timeout=5
    )

    assert response.status_code == 200
    assert "text/html" in response.headers["Content-Type"]
    assert "电动车维修工作台" in response.text


def test_static_resources():
    response = requests.get(BASE_URL, timeout=5)
    assert response.status_code == 200

    # 动态提取 JS 和 CSS 资源路径
    paths = re.findall(
        r'/assets/[\w.-]+\.(?:js|css)',
        response.text
    )

    assert any(path.endswith(".js") for path in paths)
    assert any(path.endswith(".css") for path in paths)

    for path in paths:
        res = requests.get(f"{BASE_URL}{path}", timeout=5)
        assert res.status_code == 200

        if path.endswith(".js"):
            assert "javascript" in res.headers["Content-Type"]
        else:
            assert "text/css" in res.headers["Content-Type"]
