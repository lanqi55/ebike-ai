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
        f"{BASE_URL}",
        timeout=5
    )

    assert response.status_code == 200
    assert "text/html" in response.headers["Content-Type"]
    assert "电动车维修工作台" in response.text
