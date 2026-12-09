import pytest

from app.config import Settings
from app.schemas import AnalysisPlan, ChatRequest, PlanningResult, QuestionFilter
from app.services import chatbot_service


@pytest.fixture
def live_service():
    return chatbot_service.ChatbotService(Settings(
        app_mode="live",
        gemini_api_key="test",
        gemini_model="test",
        powerbi_tenant_id="test",
        powerbi_client_id="test",
        powerbi_dataset_id="test",
    ))


def test_greeting_skips_analysis(live_service, monkeypatch):
    def unexpected_service(*args):
        pytest.fail("A greeting must not invoke Gemini or Power BI")

    monkeypatch.setattr(chatbot_service, "GeminiService", unexpected_service)
    answer, rows, filters, dax = live_service.respond(ChatRequest(question="Hi!", session_id="test"))
    assert answer.startswith("Hi!") and rows == [] and filters == {} and dax is None


def test_explicit_count_uses_verified_filter_mapping(live_service):
    metadata = live_service.metadata.get_model("sales")
    question = "count total number of rows in the sales table with payment method = upi"
    plan = chatbot_service.explicit_count_plan(question, metadata)
    assert plan == AnalysisPlan(
        operation="count",
        table="Sales",
        filters=[QuestionFilter(key="payment_method", values=["upi"])],
    )
    assert chatbot_service.explicit_count_plan(question + " and city = Delhi", metadata) is None


@pytest.mark.parametrize("active_filters, expected_filters", [
    ({}, {"payment_method": ["upi"]}),
    ({"payment_method": ["UPI", "Cash"], "city": ["Delhi"]}, {"payment_method": ["UPI"], "city": ["Delhi"]}),
    ({"payment_method": ["Cash"]}, {}),
])
def test_question_filter_respects_report_context(live_service, monkeypatch, active_filters, expected_filters):
    metadata = live_service.metadata.get_model("sales")
    monkeypatch.setattr(live_service.metadata, "get_published_model", lambda *args: metadata)

    class Planner:
        def __init__(self, *args):
            pass

        def create_plan(self, *args):
            return PlanningResult(
                disposition="query",
                analysis=AnalysisPlan(
                    operation="count",
                    table="Sales",
                    filters=[QuestionFilter(key="payment_method", values=["upi"])],
                ),
            )

    class PowerBI:
        def __init__(self, *args):
            pass

        def execute_dax(self, token, dax):
            if '"FilterKey"' in dax:
                return {"results": [{"tables": [{"rows": []}]}]}
            assert expected_filters
            payment = expected_filters["payment_method"][0]
            assert f'TREATAS({{"{payment}"}}, \'Sales\'[Payment Method])' in dax
            if "city" in expected_filters:
                assert 'TREATAS({"Delhi"}, \'Sales\'[City])' in dax
            return {"results": [{"tables": [{"rows": [{"[Total Records]": 24}]}]}]}

    monkeypatch.setattr(chatbot_service, "GeminiService", Planner)
    monkeypatch.setattr(chatbot_service, "PowerBIService", PowerBI)

    class Auth:
        def __init__(self, *args):
            pass

        def get_access_token(self):
            return "test"

    monkeypatch.setattr(chatbot_service, "AuthService", Auth)
    request = ChatRequest(question="How many sales records used UPI?", session_id="test", filters=active_filters)
    answer, rows, applied, dax = live_service.respond(request)
    assert applied == expected_filters
    if expected_filters:
        assert rows == [{"[Total Records]": 24}] and dax is not None
    else:
        assert "conflicts" in answer and rows == [] and dax is None
