from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from httpx2 import ReadTimeout

from app.main import app
from app.routes import chat
from app.services.gemini_service import GeminiService, GeminiTimeoutError


def test_gemini_deadline_disables_retries_and_turns_timeout_into_service_error(monkeypatch):
    make_client = Mock()
    make_client.return_value.models.generate_content.side_effect = ReadTimeout("simulated upstream delay")
    monkeypatch.setattr("app.services.gemini_service.genai.Client", make_client)
    planner = GeminiService("test-key", "test-model", timeout_seconds=7)
    options = make_client.call_args.kwargs["http_options"]
    assert options.timeout == 7000 and options.retry_options.attempts == 1
    with pytest.raises(GeminiTimeoutError):
        planner.create_plan("Example question", {})


def test_chat_returns_a_clear_timeout_message(monkeypatch):
    def timed_out(*args):
        raise GeminiTimeoutError

    monkeypatch.setattr(chat.ChatbotService, "respond", timed_out)
    response = TestClient(app).post("/chat", json={"question": "Example question", "session_id": "timeout-test"})
    assert response.status_code == 504
    assert response.json()["detail"]["error"] == {
        "code": "GEMINI_TIMEOUT",
        "message": "Gemini is not working. The request timed out.",
    }
