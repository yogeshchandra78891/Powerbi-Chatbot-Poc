from uuid import uuid4
from pathlib import Path

from fastapi.testclient import TestClient

from app import config
from app.config import Settings
from app.main import app
from app.routes import chat
from app.schemas import AnalysisPlan
from app.services.chat_history import append_exchange, begin_exchange, clear_history


def test_live_development_automatically_reads_the_local_package_key(monkeypatch):
    key = "c" * 64
    read_text = Path.read_text

    def read_key(path, *args, **kwargs):
        if path == config.BACKEND_DIR / ".local-visual-key":
            return key
        return read_text(path, *args, **kwargs)

    monkeypatch.delenv("LOCAL_VISUAL_TOKEN", raising=False)
    monkeypatch.setattr(Path, "read_text", read_key)
    assert Settings(app_mode="live", app_env="development").local_visual_token.get_secret_value() == key
    assert Settings(app_mode="mock", app_env="development").local_visual_token is None
    assert Settings(app_mode="live", app_env="production").local_visual_token is None


def test_completed_messages_are_restored_when_power_bi_creates_a_new_visual_session(monkeypatch):
    token = "a" * 32
    settings = Settings(app_mode="mock", local_visual_token=token)
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    headers = {"X-Local-Visual-Token": token}
    session = f"pbi-chat-{uuid4().hex}"
    reopened_url = f"/chat/history/pbi-chat-{uuid4().hex}"
    with TestClient(app, client=("127.0.0.1", 50000)) as first:
        answer = first.post("/chat", headers=headers, json={
            "question": "How many UPI orders?",
            "session_id": session,
            "filters": {"payment_method": ["UPI"]},
        })
        assert answer.status_code == 200
    with TestClient(app, client=("127.0.0.1", 50001)) as reopened:
        assert reopened.get(reopened_url).status_code == 401
        restored = reopened.get(reopened_url, headers=headers)
        assert restored.headers["cache-control"] == "no-store"
        assert restored.json()["messages"] == [
            {"role": "user", "content": "How many UPI orders?"},
            {"role": "assistant", "content": answer.json()["answer"]},
        ]
        different_token = "b" * 32
        settings = Settings(app_mode="mock", local_visual_token=different_token)
        assert reopened.get(reopened_url, headers=headers).status_code == 401
        assert reopened.get(reopened_url, headers={"X-Local-Visual-Token": different_token}).json() == {"messages": []}
        settings = Settings(app_mode="mock", local_visual_token=token)
        assert reopened.post(f"{reopened_url}/clear", headers=headers).status_code == 204
        assert reopened.get(f"/chat/history/{session}", headers=headers).json() == {"messages": []}


def test_planner_context_is_bounded_and_scoped_to_pairing_and_dataset():
    plan = AnalysisPlan(operation="count", table="Sales")
    key = uuid4().bytes
    session, context = begin_exchange("sales", key, "first-dataset")
    assert context is None
    for number in range(4):
        append_exchange("sales", key, session, f"Question {number}", "Power BI answer", plan)
    _, context = begin_exchange("sales", key, "first-dataset")
    assert len(context["recent_messages"]) == 6
    assert context["recent_messages"][0]["content"] == "Question 1"
    assert "Power BI answer" not in str(context)
    assert context["previous_plan"] == {"operation": "count", "table": "Sales"}
    assert begin_exchange("sales", uuid4().bytes, "first-dataset")[1] is None
    assert begin_exchange("other", key, "first-dataset")[1] is None
    assert begin_exchange("sales", key, "other-dataset")[1] is None
    clear_history("sales", key)
    append_exchange("sales", key, session, "Pending", "Stale answer", plan)
    assert begin_exchange("sales", key, "other-dataset")[1] is None
