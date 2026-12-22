from unittest.mock import Mock, call
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import POWERBI_READ_ONLY_SCOPE, Settings
from app.main import app
from app.routes import chat
from app.schemas import ChatRequest, QueryDecision
from app.services import chatbot_service
from app.services.powerbi_service import require_read_only_dax


@pytest.fixture
def direct_service(monkeypatch):
    settings = Settings(
        gemini_api_key="test", gemini_model="test",
        powerbi_tenant_id="test", powerbi_client_id="test", powerbi_dataset_id="test",
        powerbi_scope=POWERBI_READ_ONLY_SCOPE, model_alias="sales", max_result_rows=2,
    )
    service = chatbot_service.ChatbotService(settings)
    metadata = {
        "tables": [{"name": "Shipments", "columns": [{"name": "Date", "data_type": "datetime"}]}],
        "relationships": [{"FromTable": "Shipments", "ToTable": "Carrier", "IsActive": True}],
    }
    gemini, powerbi, auth = Mock(), Mock(), Mock()
    monkeypatch.setattr(service.metadata, "get_cached_model", lambda *args: metadata)
    monkeypatch.setattr(service.metadata, "get_published_model", lambda *args: metadata)
    monkeypatch.setattr(chatbot_service, "GeminiService", lambda *args: gemini)
    monkeypatch.setattr(chatbot_service, "PowerBIService", lambda *args: powerbi)
    monkeypatch.setattr(chatbot_service, "AuthService", auth)
    return service, gemini, powerbi, auth


def test_chat_executes_gemini_dax_then_formats_only_the_displayed_rows(direct_service):
    service, gemini, powerbi, auth = direct_service
    workflow = Mock()
    workflow.attach_mock(gemini, "gemini")
    workflow.attach_mock(powerbi, "powerbi")
    query = """
EVALUATE
VAR FirstDate = MIN('Shipments'[Date])
VAR LastDate = MAX('Shipments'[Date])
RETURN FILTER('Shipments', 'Shipments'[Date] IN {FirstDate, LastDate})
""".strip()
    gemini.create_query.return_value = QueryDecision(disposition="query", dax=query)
    gemini.format_answer.return_value = "Here are shipments from the earliest and latest dates."
    result_rows = [
        {"Shipments[Date]": "2026-01-01", "Shipments[Carrier]": "A"},
        {"Shipments[Date]": "2026-07-01", "Shipments[Carrier]": "B"},
        {"Shipments[Date]": "2026-07-01", "Shipments[Carrier]": "C"},
    ]
    powerbi.execute_dax.return_value = {"results": [{"tables": [{"rows": result_rows}]}]}
    question = "List shipments on the earliest and latest date"
    answer, rows, dax = service.respond(ChatRequest(
        question=question, session_id="test", filters={"region": ["Old visual slicer"]},
    ))
    query_args, query_options = gemini.create_query.call_args
    assert query_args[0] == question
    assert query_args[1]["relationships"][0]["IsActive"]
    assert query_options["row_limit"] == 3
    assert "Old visual slicer" not in str(workflow.mock_calls)
    assert workflow.mock_calls == [
        call.gemini.create_query(*query_args, **query_options),
        call.powerbi.execute_dax(auth.return_value.get_access_token.return_value, query),
        call.gemini.format_answer(question, result_rows[:2], more_rows=True),
    ]
    assert dax == query and rows == result_rows[:2]
    assert answer.startswith(gemini.format_answer.return_value)
    assert "Date | Carrier" in answer and "More rows matched" in answer


@pytest.mark.parametrize("query", [
    "UPDATE Shipments SET Date = 1",
    "EVALUATE 'Shipments'; DELETE FROM Shipments",
    "EVALUATE 'Shipments' EVALUATE 'Other Table'",
])
def test_chat_rejects_commands_outside_a_single_read_query(direct_service, query):
    service, gemini, powerbi, _ = direct_service
    gemini.create_query.return_value = QueryDecision(disposition="query", dax=query)
    with pytest.raises(ValueError, match="single read-only DAX query"):
        service.respond(ChatRequest(question="Find shipments", session_id="test"))
    powerbi.execute_dax.assert_not_called()
    gemini.format_answer.assert_not_called()


def test_query_only_definitions_and_quoted_text_are_allowed():
    query = 'DEFINE VAR Label = "Update; Delete"\nEVALUATE ROW("Label", Label)'
    assert require_read_only_dax(query) == query


def test_chat_requires_read_scope(direct_service):
    service, _, powerbi, auth = direct_service
    service.settings.powerbi_scope = "https://analysis.windows.net/powerbi/api/Dataset.ReadWrite.All"
    with pytest.raises(ValueError, match="requires POWERBI_SCOPE to request Dataset.Read.All"):
        service.respond(ChatRequest(question="Count shipments", session_id="test"))
    auth.assert_not_called()
    powerbi.execute_dax.assert_not_called()


@pytest.mark.parametrize(("rows", "formatted"), [
    ([{"[Total]": 8}], "There were 8 shipments."),
    ([], "There were no matching shipments."),
])
def test_chat_returns_geminis_answer_for_scalar_and_empty_results(direct_service, rows, formatted):
    service, gemini, powerbi, _ = direct_service
    gemini.create_query.return_value = QueryDecision(disposition="query", dax="EVALUATE 'Shipments'")
    powerbi.execute_dax.return_value = {"results": [{"tables": [{"rows": rows}]}]}
    gemini.format_answer.return_value = formatted
    answer, data, _ = service.respond(ChatRequest(question="How many shipments?", session_id="test"))
    assert answer == formatted
    assert data == rows
    gemini.format_answer.assert_called_once_with("How many shipments?", rows, more_rows=False)


def test_powerbi_failure_does_not_request_an_answer_from_gemini(direct_service):
    service, gemini, powerbi, _ = direct_service
    gemini.create_query.return_value = QueryDecision(disposition="query", dax="EVALUATE 'Shipments'")
    powerbi.execute_dax.side_effect = ValueError("Power BI rejected the generated DAX query.")
    with pytest.raises(ValueError, match="Power BI rejected"):
        service.respond(ChatRequest(question="Find shipments", session_id="test"))
    gemini.format_answer.assert_not_called()


def test_metadata_question_lists_columns_without_executing_report_dax(direct_service):
    service, gemini, powerbi, _ = direct_service
    gemini.create_query.return_value = QueryDecision(disposition="list_columns", metadata_table="Shipments")
    answer, rows, dax = service.respond(ChatRequest(question="List columns of shipments", session_id="test"))
    assert answer == "Visible columns in Shipments (1)\nDate"
    assert rows == [{"Column": "Date"}]
    assert dax is None
    powerbi.execute_dax.assert_not_called()
    gemini.format_answer.assert_not_called()


def test_greeting_replies_with_gemini_when_power_bi_schema_is_cold(direct_service, monkeypatch):
    service, gemini, powerbi, auth = direct_service
    monkeypatch.setattr(service.metadata, "get_cached_model", lambda *args: None)
    load_schema = Mock(side_effect=AssertionError("A greeting does not need the Power BI schema."))
    monkeypatch.setattr(service.metadata, "get_published_model", load_schema)
    gemini.create_query.return_value = QueryDecision(disposition="introduction", reply="Hi! How can I help?")

    assert service.respond(ChatRequest(question="hi", session_id="test")) == ("Hi! How can I help?", [], None)
    gemini.create_query.assert_called_once()
    assert gemini.create_query.call_args.args == ("hi", None)
    auth.assert_not_called()
    load_schema.assert_not_called()
    powerbi.execute_dax.assert_not_called()
    gemini.format_answer.assert_not_called()


def test_report_question_loads_schema_when_gemini_needs_it(direct_service, monkeypatch):
    service, gemini, powerbi, auth = direct_service
    monkeypatch.setattr(service.metadata, "get_cached_model", lambda *args: None)
    metadata = {"tables": [{"name": "Shipments", "columns": []}]}
    load_schema = Mock(return_value=metadata)
    monkeypatch.setattr(service.metadata, "get_published_model", load_schema)
    dax = "EVALUATE ROW(\"Count\", COUNTROWS('Shipments'))"
    gemini.create_query.side_effect = [
        QueryDecision(disposition="needs_model"), QueryDecision(disposition="query", dax=dax),
    ]
    powerbi.execute_dax.return_value = {"results": [{"tables": [{"rows": [{"[Count]": 8}]}]}]}
    gemini.format_answer.return_value = "There were 8 shipments."

    assert service.respond(ChatRequest(question="How many shipments?", session_id="test"))[0] == "There were 8 shipments."
    assert [request.args[1] for request in gemini.create_query.call_args_list] == [None, metadata]
    get_token = auth.return_value.get_access_token
    get_token.assert_called_once_with()
    load_schema.assert_called_once_with("sales", powerbi, get_token.return_value)
    powerbi.execute_dax.assert_called_once_with(get_token.return_value, dax)


def test_api_returns_formatted_answer_and_keeps_dax_for_follow_ups(direct_service, monkeypatch):
    service, gemini, powerbi, _ = direct_service
    token = uuid4().hex
    settings = service.settings.model_copy(update={
        "local_visual_token": Settings(local_visual_token=token).local_visual_token,
        "enable_debug_dax": False,
    })
    monkeypatch.setattr(chat, "get_settings", lambda: settings)
    dax = "EVALUATE ROW(\"Count\", COUNTROWS('Shipments'))"
    gemini.create_query.return_value = QueryDecision(disposition="query", dax=dax)
    gemini.format_answer.return_value = "There were 8 shipments."
    rows = [{"[Count]": 8}]
    powerbi.execute_dax.return_value = {"results": [{"tables": [{"rows": rows}]}]}

    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        first = client.post("/chat", headers={"X-Local-Visual-Token": token}, json={
            "question": "Count shipments", "session_id": f"pbi-chat-{uuid4().hex}",
        })
        assert first.status_code == 200
        assert first.json()["answer"] == gemini.format_answer.return_value
        assert first.json()["data"] == rows
        assert first.json()["dax"] is None
        follow_up = client.post("/chat", headers={"X-Local-Visual-Token": token}, json={
            "question": "And for last month?", "session_id": f"pbi-chat-{uuid4().hex}",
        })
        assert follow_up.status_code == 200
        context = gemini.create_query.call_args.kwargs["context"]
        assert context["previous_dax"] == dax
        assert context["recent_messages"][0]["content"] == "Count shipments"
        assert "There were 8 shipments." not in str(context)
