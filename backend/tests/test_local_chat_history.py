from uuid import uuid4
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from app import config
from app.config import Settings
from app.main import app
from app.routes import chat
from app.schemas import QueryDecision
from app.services.chat_history import append_exchange, begin_exchange, clear_history
from app.services import chatbot_service


def test_live_development_automatically_reads_the_local_package_key(monkeypatch):
    key = "c" * 64
    read_text = Path.read_text

    def read_key(path, *args, **kwargs):
        if path == config.BACKEND_DIR / ".local-visual-key":
            return key
        return read_text(path, *args, **kwargs)

    monkeypatch.delenv("LOCAL_VISUAL_TOKEN", raising=False)
    monkeypatch.setattr(Path, "read_text", read_key)
    assert Settings(app_env="development").local_visual_token.get_secret_value() == key
    assert Settings(app_env="production").local_visual_token is None


def test_completed_messages_are_restored_when_power_bi_creates_a_new_visual_session(monkeypatch):
    token = "a" * 32
    settings = Settings(local_visual_token=token, model_alias="sales", powerbi_dataset_id="history-model")
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    monkeypatch.setattr(chat.ChatbotService, "respond", lambda *args: ("There were 8 orders.", [{"[Order Count]": 8}], None))
    headers = {"X-Local-Visual-Token": token}
    session = f"pbi-chat-{uuid4().hex}"
    reopened_url = f"/chat/history/pbi-chat-{uuid4().hex}"
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as first:
        answer = first.post("/chat", headers=headers, json={
            "question": "How many UPI orders?",
            "session_id": session,
            "filters": {"payment_method": ["UPI"]},
        })
        assert answer.status_code == 200
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50001)) as reopened:
        assert reopened.get(reopened_url).status_code == 401
        restored = reopened.get(reopened_url, headers=headers)
        assert restored.headers["cache-control"] == "no-store"
        assert restored.json()["messages"] == [
            {"role": "user", "content": "How many UPI orders?"},
            {"role": "assistant", "content": answer.json()["answer"]},
        ]
        different_token = "b" * 32
        original_settings = settings
        settings = settings.model_copy(update={"local_visual_token": Settings(local_visual_token=different_token).local_visual_token})
        assert reopened.get(reopened_url, headers=headers).status_code == 401
        assert reopened.get(reopened_url, headers={"X-Local-Visual-Token": different_token}).json() == {"messages": []}
        settings = original_settings
        assert reopened.post(f"{reopened_url}/clear", headers=headers).status_code == 204
        assert reopened.get(f"/chat/history/{session}", headers=headers).json() == {"messages": []}


def test_query_context_is_bounded_and_scoped_to_pairing_and_dataset():
    dax = "EVALUATE ROW(\"Count\", COUNTROWS('Sales'))"
    key = uuid4().bytes
    session, context = begin_exchange("sales", key, "first-dataset")
    assert context is None
    for number in range(4):
        append_exchange("sales", key, session, f"Question {number}", "Power BI answer", dax=dax)
    _, context = begin_exchange("sales", key, "first-dataset")
    assert len(context["recent_messages"]) == 6
    assert context["recent_messages"][0]["content"] == "Question 1"
    assert "Power BI answer" not in str(context)
    assert context["previous_dax"] == dax
    assert begin_exchange("sales", uuid4().bytes, "first-dataset")[1] is None
    assert begin_exchange("other", key, "first-dataset")[1] is None
    assert begin_exchange("sales", key, "other-dataset")[1] is None
    clear_history("sales", key)
    append_exchange("sales", key, session, "Pending", "Stale answer", dax=dax)
    assert begin_exchange("sales", key, "other-dataset")[1] is None


def test_gemini_replies_with_context_across_page_changes_and_rejects_unrelated_questions(monkeypatch):
    token = uuid4().hex
    settings = Settings(
        local_visual_token=token, model_alias="sales", powerbi_dataset_id="name-memory-test",
        gemini_api_key="test-key", gemini_model="test-model", powerbi_client_id="test", powerbi_tenant_id="test",
    )
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    powerbi = Mock()
    metadata = Mock()
    metadata.get_cached_model.return_value = None
    gemini = Mock()
    mock_auth = Mock()
    monkeypatch.setattr(chatbot_service, "GeminiService", lambda *args: gemini)
    monkeypatch.setattr(chatbot_service, "PowerBIService", lambda *args: powerbi)
    monkeypatch.setattr(chatbot_service, "AuthService", lambda *args: mock_auth)
    monkeypatch.setattr(chatbot_service, "get_metadata_service", lambda *args: metadata)

    def respond(question, metadata, *, context, today, row_limit):
        name = context.get("remembered_name")
        if question == "Hi my name is Yogesh":
            assert not context
            return QueryDecision(disposition="introduction", reply="Nice to meet you, Yogesh.", introduced_name="Yogesh")
        if question == "How are you?":
            assert context["introductory_messages"][0]["content"] == "Hi my name is Yogesh"
            return QueryDecision(disposition="introduction", reply=f"I'm ready to help with your report, {name}.")
        if question == "What's the weather tomorrow?":
            return QueryDecision(disposition="out_of_scope")
        return QueryDecision(disposition="introduction", reply=f"You're {name}." if name else "You haven't shared a name yet.")

    gemini.create_query.side_effect = respond
    headers = {"X-Local-Visual-Token": token}
    original = f"pbi-chat-{uuid4().hex}"
    reopened = f"pbi-chat-{uuid4().hex}"

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        def ask(question, session):
            response = client.post("/chat", headers=headers, json={"question": question, "session_id": session})
            assert response.status_code == 200
            assert response.json()["data"] == []
            return response.json()["answer"]

        assert ask("Hi my name is Yogesh", original) == "Nice to meet you, Yogesh."
        assert ask("What is my Name?", reopened) == "You're Yogesh."
        assert ask("How are you?", reopened) == "I'm ready to help with your report, Yogesh."
        assert ask("What's the weather tomorrow?", reopened) == chatbot_service.OUT_OF_SCOPE
        assert ask("What is my name?", reopened) == "You're Yogesh."
        assert client.post(f"/chat/history/{reopened}/clear", headers=headers).status_code == 204
        assert ask("What is my name?", reopened) == "You haven't shared a name yet."
    powerbi.execute_dax.assert_not_called()
    gemini.format_answer.assert_not_called()
    mock_auth.get_access_token.assert_not_called()
    metadata.get_published_model.assert_not_called()
