import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from httpx2 import ReadTimeout

from app.config import Settings
from app.main import app
from app.routes import chat
from app.services.gemini_service import GeminiResponseError, GeminiService, GeminiTimeoutError


@pytest.fixture
def gemini_client(monkeypatch):
    make_client = MagicMock()
    generate_content = AsyncMock()
    make_client.return_value.aio.__aenter__.return_value.models.generate_content = generate_content
    monkeypatch.setattr("app.services.gemini_service.genai.Client", make_client)
    return make_client, generate_content


@pytest.mark.parametrize("stage", ["query", "answer"])
def test_gemini_deadline_disables_retries_and_turns_timeout_into_service_error(gemini_client, stage):
    make_client, generate = gemini_client
    generate.side_effect = ReadTimeout("simulated upstream delay")
    gemini = GeminiService("test-key", "test-model", timeout_seconds=7)
    with pytest.raises(GeminiTimeoutError):
        if stage == "query":
            gemini.create_query("Example question", {"tables": []}, context={}, today="2026-12-18", row_limit=10)
        else:
            gemini.format_answer("Example question", [], more_rows=False)
    options = make_client.call_args.kwargs["http_options"]
    assert options.timeout == 7000 and options.retry_options.attempts == 1


def test_gemini_formatting_request_only_contains_question_and_result_data(gemini_client):
    _, generate = gemini_client
    generate.return_value.text = '{"answer":"There were 8 shipments."}'
    gemini = GeminiService("test-key", "test-model")
    rows = [{"[Total]": 8}]
    assert gemini.format_answer("How many shipments?", rows, more_rows=False) == "There were 8 shipments."
    assert json.loads(generate.call_args.kwargs["contents"]) == {
        "question": "How many shipments?", "rows": rows, "more_rows": False,
    }


def test_gemini_rejects_an_empty_formatted_answer(gemini_client):
    _, generate = gemini_client
    generate.return_value.text = '{"answer":"  "}'
    gemini = GeminiService("test-key", "test-model")
    with pytest.raises(GeminiResponseError, match="invalid response"):
        gemini.format_answer("How many shipments?", [], more_rows=False)


def test_chat_returns_a_clear_timeout_message(monkeypatch):
    def timed_out(*args):
        raise GeminiTimeoutError

    monkeypatch.setattr(chat.ChatbotService, "respond", timed_out)
    monkeypatch.setattr(chat, "get_settings", lambda: Settings(local_visual_token=None))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        response = client.post("/chat", json={"question": "Example question", "session_id": "timeout-test"})
    assert response.status_code == 504
    assert response.json()["detail"]["error"] == {
        "code": "GEMINI_TIMEOUT",
        "message": "Gemini is not working. The request timed out.",
    }
