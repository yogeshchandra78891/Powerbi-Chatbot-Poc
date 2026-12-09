from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_mock_upi_answer():
    response = client.post("/chat", json={"question": "How many UPI orders?", "model_id": "sales", "session_id": "test", "filters": {"payment_method": ["UPI"]}})
    assert response.status_code == 200
    assert response.json()["data"] == [{"UPI Orders": 24}]


def test_invalid_filter_rejected():
    response = client.post("/chat", json={"question": "total sales", "model_id": "sales", "session_id": "test", "filters": {"unknown": ["x"]}})
    assert response.status_code == 400
