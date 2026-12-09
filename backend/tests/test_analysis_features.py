from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.core.query_validator import PlanValidationError, validate_plan
from app.main import app
from app.routes import chat
from app.schemas import AnalysisPlan, ChatRequest, DateFilter, MetricSpec, PlanningResult, QuestionFilter
from app.services import chatbot_service
from app.services.metadata_service import normalize_published_schema


@pytest.fixture
def analysis_service(monkeypatch):
    settings = Settings(
        app_env="development", app_mode="live", model_alias="sales",
        gemini_api_key="test", gemini_model="test", powerbi_tenant_id="test",
        powerbi_client_id="test", powerbi_dataset_id="test", local_visual_token="x" * 32,
        record_list_dataset_id="test", record_list_table="*", record_list_columns=["*"],
        distinct_values_dataset_id="test", distinct_values_columns={"*": ["*"]},
    )
    source = [
        ("Customer Name", "String"), ("City", "String"), ("Region", "String"),
        ("Sales Channel", "String"), ("Payment Method", "String"), ("Order ID", "String"),
        ("Quantity", "Int64"), ("Amount", "Double"), ("Order Date", "DateTime"), ("Ship Date", "DateTime"),
    ]
    metadata = normalize_published_schema("sales", [
        [{"Name": "Sales"}],
        [{"Table": "Sales", "Name": name, "DataType": kind} for name, kind in source],
        [{"Table": "Sales", "Name": "Revenue"}], [],
    ])
    service = chatbot_service.ChatbotService(settings, today=date(2026, 12, 9))
    planner, powerbi, auth = Mock(), Mock(), Mock()
    monkeypatch.setattr(service.metadata, "get_published_model", lambda *args: metadata)
    monkeypatch.setattr(chatbot_service, "AuthService", lambda *args: auth)
    monkeypatch.setattr(chatbot_service, "GeminiService", lambda *args: planner)
    monkeypatch.setattr(chatbot_service, "PowerBIService", lambda *args: powerbi)
    return service, planner, powerbi, metadata


def payload(rows):
    return {"results": [{"tables": [{"rows": rows}]}]}


def test_last_month_orders_combines_numeric_date_and_report_filters(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="count", table="Sales",
        date_filter=DateFilter(period="last_month"),
        filters=[QuestionFilter(key="'Sales'[Amount]", operator="gt", values=["500"])],
    ))
    powerbi.execute_dax.return_value = payload([{"[Total Records]": 4}])
    answer, rows, _, dax = service.respond(ChatRequest(
        question="Count orders over 500 last month", session_id="test", filters={"sales_channel": ["Online"]},
    ))
    assert answer == "Date range on Order Date: between 1 Nov 2026 and 30 Nov 2026.\n[Total Records]: 4."
    assert rows == [{"[Total Records]": 4}]
    assert dax == (
        'EVALUATE\nCALCULATETABLE(\n    ROW("Total Records", COUNTROWS(\'Sales\')),\n'
        '    TREATAS({"Online"}, \'Sales\'[Sales Channel]),\n'
        "    KEEPFILTERS(FILTER(ALL('Sales'[Amount]), NOT ISBLANK('Sales'[Amount]) && 'Sales'[Amount] > 500)),\n"
        "    KEEPFILTERS(FILTER(ALL('Sales'[Order Date]), 'Sales'[Order Date] >= DATE(2026,11,1) "
        "&& 'Sales'[Order Date] < DATE(2026,12,1)))\n)"
    )


def test_first_day_of_this_month_is_enough_to_list_records(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="list_records", table="Sales", select_columns=["Customer Name"],
        date_filter=DateFilter(period="first_day_this_month"),
    ))
    powerbi.execute_dax.return_value = payload([{"Sales[Customer Name]": "Demo"}])
    answer, rows, _, dax = service.respond(ChatRequest(
        question="List customer names who placed an order on the first day of this month", session_id="test",
    ))
    assert rows == [{"Customer Name": "Demo"}]
    assert "1 Dec 2026" in answer
    assert "'Sales'[Order Date] < DATE(2026,12,2)" in dax


def test_monthly_order_count_is_ordered_and_truncation_is_reported(analysis_service):
    service, planner, powerbi, _ = analysis_service
    service.settings.max_result_rows = 1
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="count", table="Sales", time_grain="month", date_filter=DateFilter(period="this_year"),
    ))
    powerbi.execute_dax.return_value = payload([
        {"[Period]": "2026-01-01T00:00:00", "[Total]": 2}, {"[Period]": "2026-03-01T00:00:00", "[Total]": 3},
    ])
    answer, rows, _, dax = service.respond(ChatRequest(question="Monthly order count this year", session_id="test"))
    assert rows == [{"[Period]": "2026-01-01T00:00:00", "[Total]": 2}]
    assert "2026-01-01 | 2" in answer and "More periods matched" in answer
    assert "TOPN(2, ADDCOLUMNS(DISTINCT(SELECTCOLUMNS(" in dax
    assert "EDATE(PeriodStart, 1)" in dax
    assert dax.endswith("ORDER BY [Period] ASC")


def test_group_by_multiple_fields_caps_results_and_combines_filters(analysis_service):
    service, planner, powerbi, _ = analysis_service
    service.settings.max_result_rows = 1
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="group_by", table="Sales", dimension_columns=["City", "Region"], aggregation="average",
        column="Amount", filters=[QuestionFilter(key="payment_method", values=["UPI"])],
    ))
    powerbi.execute_dax.side_effect = [
        payload([]),
        payload([
            {"Sales[City]": "Mumbai", "Sales[Region]": "West", "[Total]": 25},
            {"Sales[City]": "Pune", "Sales[Region]": "West", "[Total]": 10},
        ]),
    ]
    answer, rows, _, dax = service.respond(ChatRequest(
        question="Average amount by city and region for UPI", session_id="test", filters={"sales_channel": ["Online"]},
    ))
    assert len(rows) == 1 and "Mumbai | West | 25" in answer and "More groups matched" in answer
    assert dax == (
        'EVALUATE\nCALCULATETABLE(\n    TOPN(2, SUMMARIZECOLUMNS(\'Sales\'[City], \'Sales\'[Region], '
        '"Total", AVERAGE(\'Sales\'[Amount])), [Total], DESC, \'Sales\'[City], ASC, \'Sales\'[Region], ASC),\n'
        '    TREATAS({"Online"}, \'Sales\'[Sales Channel]),\n    TREATAS({"UPI"}, \'Sales\'[Payment Method])\n)'
        "\nORDER BY [Total] DESC, 'Sales'[City] ASC, 'Sales'[Region] ASC"
    )


@pytest.mark.parametrize("aggregation, column, dax_metric", [
    ("count", None, "COUNTROWS('Sales')"),
    ("count", "Order ID", "COUNTA('Sales'[Order ID])"),
    ("distinct_count", "Order ID", "DISTINCTCOUNT('Sales'[Order ID])"),
    ("minimum", "Amount", "MIN('Sales'[Amount])"),
    ("maximum", "Order Date", "MAX('Sales'[Order Date])"),
])
def test_rankings_use_selected_aggregation(analysis_service, aggregation, column, dax_metric):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="top_n", table="Sales", limit=5,
        dimension_columns=["City"], column=column, aggregation=aggregation,
    ))
    powerbi.execute_dax.return_value = payload([{"Sales[City]": "Mumbai", "[Total]": 5}])
    answer, _, _, dax = service.respond(ChatRequest(question="Top 5 cities by selected metric", session_id="test"))
    assert "1. Mumbai | 5" in answer
    assert dax == (
        f'EVALUATE\nTOPN(5, SUMMARIZECOLUMNS(\'Sales\'[City], "Total", {dax_metric}), [Total], DESC, \'Sales\'[City], ASC)'
        "\nORDER BY [Total] DESC, 'Sales'[City] ASC"
    )


def test_grouping_rejects_invalid_fields_and_aggregations(analysis_service):
    _, _, _, metadata = analysis_service
    with pytest.raises(ValidationError):
        AnalysisPlan(operation="group_by", table="Sales", dimension_columns=["City"] * 4)
    with pytest.raises(ValidationError):
        AnalysisPlan(operation="group_by", table="Sales", aggregation="median")
    base = AnalysisPlan(operation="group_by", table="Sales", dimension_columns=["City"], aggregation="count")
    for updates, message in [
        ({"column": "City", "aggregation": "average"}, "numeric column"),
        ({"dimension_columns": ["City", "City"]}, "different grouping fields"),
        ({"dimension_columns": ["Hidden"]}, "dimension is not available"),
        ({"aggregation": "distinct_count"}, "metric column"),
    ]:
        with pytest.raises(PlanValidationError, match=message):
            validate_plan(base.model_copy(update=updates), metadata, 20)


def test_share_applies_question_filter_only_inside_numerator(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="share", table="Sales", metric=MetricSpec(operation="count"),
        filters=[QuestionFilter(key="payment_method", values=["UPI"])],
    ))
    powerbi.execute_dax.side_effect = [payload([]), payload([{"[Percentage]": 0}])]
    answer, _, _, dax = service.respond(ChatRequest(
        question="What percent of orders used UPI?", session_id="test",
        filters={"sales_channel": ["Online"], "payment_method": ["Cash"]},
    ))
    assert answer == "Share: 0.00%."
    assert dax == (
        'EVALUATE\nCALCULATETABLE(\n    ROW("Percentage", DIVIDE(COALESCE(CALCULATE(COUNTROWS(\'Sales\'), '
        'KEEPFILTERS(TREATAS({"UPI"}, \'Sales\'[Payment Method]))), 0), COUNTROWS(\'Sales\')) * 100),\n'
        '    TREATAS({"Online"}, \'Sales\'[Sales Channel]),\n    TREATAS({"Cash"}, \'Sales\'[Payment Method])\n)'
    )


def test_share_uses_date_range_in_numerator_and_reports_zero_denominator(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="share", table="Sales", metric=MetricSpec(operation="measure", measure_name="Revenue"),
        date_filter=DateFilter(period="last_month"),
    ))
    powerbi.execute_dax.return_value = payload([{"[Percentage]": None}])
    answer, _, _, dax = service.respond(ChatRequest(question="Share of total revenue in the last month", session_id="test"))
    assert "denominator is zero" in answer and "30 Nov 2026" in answer
    assert dax == (
        'EVALUATE\nROW("Percentage", DIVIDE(COALESCE(CALCULATE([Revenue], '
        "KEEPFILTERS(FILTER(ALL('Sales'[Order Date]), 'Sales'[Order Date] >= DATE(2026,11,1) "
        """&& 'Sales'[Order Date] < DATE(2026,12,1)))), 0), [Revenue]) * 100)"""
    )


def test_ratio_uses_the_same_report_and_question_filters_for_both_metrics(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="ratio", table="Sales", metric=MetricSpec(operation="sum", column="Amount"),
        denominator=MetricSpec(operation="distinct_count", column="Order ID"),
        filters=[QuestionFilter(key="payment_method", values=["UPI"])],
    ))
    powerbi.execute_dax.side_effect = [payload([]), payload([{"[Ratio]": 80.25}])]
    answer, _, _, dax = service.respond(ChatRequest(
        question="Average order value for UPI", session_id="test", filters={"sales_channel": ["Online"]},
    ))
    assert answer == "Ratio: 80.25."
    assert dax == (
        'EVALUATE\nCALCULATETABLE(\n    ROW("Ratio", DIVIDE(SUM(\'Sales\'[Amount]), DISTINCTCOUNT(\'Sales\'[Order ID]))),\n'
        '    TREATAS({"Online"}, \'Sales\'[Sales Channel]),\n    TREATAS({"UPI"}, \'Sales\'[Payment Method])\n)'
    )


def test_compare_preserves_order_and_escapes_dimension_values(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="compare", table="Sales", metric=MetricSpec(operation="sum", column="Amount"),
        comparison_key="sales_channel", comparison_values=["Offline", 'Online " ] EVALUATE', "Partner"],
    ))
    powerbi.execute_dax.return_value = payload([
        {"[Order]": 1, "[Comparison]": "Offline", "[Value]": 10, "[Difference]": 0, "[Percent Difference]": 0},
        {"[Order]": 2, "[Comparison]": "Online", "[Value]": 25, "[Difference]": 15, "[Percent Difference]": 150},
    ])
    answer, _, _, dax = service.respond(ChatRequest(question="Compare sales by channel", session_id="test"))
    assert "Online | 25 | 15 | 150.00%" in answer and "Difference from first" in answer
    assert 'VAR ComparisonValue1 = CALCULATE(SUM(\'Sales\'[Amount]), KEEPFILTERS(TREATAS({"Offline"}, \'Sales\'[Sales Channel])))' in dax
    assert '{"Online "" ] EVALUATE"}' in dax and '"Comparison", "Online "" ] EVALUATE"' in dax
    assert 'DIVIDE((ComparisonValue2 - ComparisonValue1), ABS(ComparisonValue1))' in dax
    assert dax.endswith("ORDER BY [Order] ASC")


def test_compare_previous_and_current_year_uses_two_explicit_windows(analysis_service):
    service, planner, powerbi, _ = analysis_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="compare", table="Sales", metric=MetricSpec(operation="count"),
        comparison_periods=[DateFilter(period="last_year"), DateFilter(period="this_year")],
    ))
    powerbi.execute_dax.return_value = payload([])
    _, _, _, dax = service.respond(ChatRequest(question="Order growth this year vs last year", session_id="test"))
    assert "'Sales'[Order Date] >= DATE(2025,1,1) && 'Sales'[Order Date] < DATE(2026,1,1)" in dax
    assert "'Sales'[Order Date] >= DATE(2026,1,1) && 'Sales'[Order Date] < DATE(2027,1,1)" in dax
    assert '"between 1 Jan 2025 and 31 Dec 2025"' in dax


def test_invalid_calculations_are_rejected_before_execution(analysis_service):
    service, planner, powerbi, metadata = analysis_service
    with pytest.raises(ValidationError):
        MetricSpec(operation="raw_dax")
    with pytest.raises(PlanValidationError, match="denominator"):
        validate_plan(AnalysisPlan(operation="ratio", table="Sales", metric=MetricSpec(operation="count")), metadata, 20)
    with pytest.raises(PlanValidationError, match="numeric column"):
        validate_plan(AnalysisPlan(
            operation="ratio", table="Sales", metric=MetricSpec(operation="count"),
            denominator=MetricSpec(operation="sum", column="City"),
        ), metadata, 20)
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="compare", table="Sales", metric=MetricSpec(operation="count"),
        comparison_key="sales_channel", comparison_values=["Online", "online"],
    ))
    with pytest.raises(ValueError, match="different values"):
        service.respond(ChatRequest(question="Compare values", session_id="test"))
    powerbi.execute_dax.assert_not_called()


def test_follow_up_uses_previous_plan_across_reopened_visuals_without_sending_rows(analysis_service, monkeypatch):
    service, planner, powerbi, _ = analysis_service
    service.settings.local_visual_token = Settings(local_visual_token=uuid4().hex).local_visual_token
    monkeypatch.setattr(chat, "get_settings", lambda: service.settings)
    token = service.settings.local_visual_token.get_secret_value()
    session = f"pbi-chat-{uuid4().hex}"
    reopened = f"pbi-chat-{uuid4().hex}"
    headers = {"X-Local-Visual-Token": token}
    query = AnalysisPlan(
        operation="list_records", table="Sales", select_columns=["Customer Name"],
        filters=[QuestionFilter(key="payment_method", values=["UPI"])],
    )

    def plan_question(question, metadata):
        context = metadata.get("conversation")
        if question == "Which customers used UPI?":
            assert context is None
            return PlanningResult(disposition="query", analysis=query)
        if context is None:
            return PlanningResult(disposition="clarify", clarification="Which previous analysis should I continue?")
        previous = AnalysisPlan.model_validate(context["previous_plan"])
        assert previous == query
        assert context["recent_messages"] == [
            {"role": "user", "content": "Which customers used UPI?"},
            {"role": "assistant", "content": "The query completed."},
        ]
        return PlanningResult(disposition="query", analysis=previous.model_copy(update={
            "filters": [*previous.filters, QuestionFilter(key="city", values=["Mumbai"])],
        }))

    planner.create_plan.side_effect = plan_question
    powerbi.execute_dax.side_effect = [
        payload([]), payload([{"Sales[Customer Name]": "Returned only in the visual"}]),
        payload([]), payload([{"Sales[Customer Name]": "Mumbai Demo"}]),
    ]
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as client:
        first = client.post("/chat", headers=headers, json={
            "question": "Which customers used UPI?", "session_id": session, "filters": {"sales_channel": ["Offline"]},
        })
        assert first.json()["data"] == [{"Customer Name": "Returned only in the visual"}]
        second = client.post("/chat", headers=headers, json={
            "question": "And for Mumbai?", "session_id": reopened, "filters": {"sales_channel": ["Online"]},
        })
        assert second.json()["data"] == [{"Customer Name": "Mumbai Demo"}]
        assert second.json()["applied_filters"] == {"payment_method": ["UPI"], "city": ["Mumbai"], "sales_channel": ["Online"]}
        dax = powerbi.execute_dax.call_args.args[1]
        assert "Offline" not in dax and 'TREATAS({"Mumbai"}, \'Sales\'[City])' in dax
        response = client.post(f"/chat/history/{reopened}/clear", headers=headers)
        assert response.status_code == 204
        after_clear = client.post("/chat", headers=headers, json={"question": "And for Mumbai?", "session_id": reopened})
        assert "Which previous analysis" in after_clear.json()["answer"]
        assert powerbi.execute_dax.call_count == 4


def test_follow_up_can_change_the_previous_ranking_direction(analysis_service):
    service, planner, powerbi, _ = analysis_service
    previous = AnalysisPlan(
        operation="top_n", table="Sales", dimension_columns=["City"], aggregation="count", limit=10,
    )
    service.context = {"previous_plan": previous.model_dump(mode="json"), "recent_messages": []}
    planner.create_plan.return_value = PlanningResult(
        disposition="query", analysis=previous.model_copy(update={"operation": "bottom_n", "limit": 5}),
    )
    powerbi.execute_dax.return_value = payload([{"Sales[City]": "Demo", "[Total]": 1}])
    answer, _, _, dax = service.respond(ChatRequest(question="Now the bottom 5", session_id="test"))
    assert answer.startswith("Bottom 1 by Record count")
    assert "TOPN(5" in dax and "ORDER BY [Total] ASC" in dax
    assert service.completed_plan.operation == "bottom_n"
