import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.routes import chat, health


@pytest.fixture
def client(monkeypatch):
    settings = Settings(
        local_visual_token=None, model_alias="sales", gemini_api_key=None, powerbi_dataset_id=None,
    )
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    monkeypatch.setattr(health, "get_settings", lambda: settings)
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        yield client


def test_health_reports_live_mode(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["mode"] == "live"


def test_chat_requires_live_configuration(client):
    response = client.post("/chat", json={"question": "How many UPI orders?", "model_id": "sales", "session_id": "test"})
    assert response.status_code == 400
    error = response.json()["detail"]
    assert error["mode"] == "live"
    assert error["data"] == []
    assert "GEMINI_API_KEY" in error["error"]["message"]
    assert "POWERBI_DATASET_ID" in error["error"]["message"]


def test_unconfigured_model_alias_is_rejected(client):
    response = client.post("/chat", json={"question": "total sales", "model_id": "unknown", "session_id": "test"})
    assert response.status_code == 400
    assert response.json()["detail"]["error"]["message"] == "The requested semantic model is not configured."
