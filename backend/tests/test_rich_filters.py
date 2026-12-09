import json
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.core.dax_builder import build_dax
from app.core.filter_mapper import FilterValidationError, validate_question_filters
from app.core.query_validator import PlanValidationError
from app.schemas import AnalysisPlan, ChatRequest, PlanningResult, QuestionFilter
from app.services import chatbot_service
from app.services.gemini_service import GeminiService, _parse_plan, _planner_json_schema
from app.services.metadata_service import normalize_published_schema


@pytest.fixture
def model():
    return normalize_published_schema("sales", [
        [{"Name": name} for name in ("Sales", "Stores", "Unrelated", "Returns")],
        [
            {"Table": "Sales", "Name": "Sales Representative", "DataType": "String"},
            {"Table": "Sales", "Name": "Customer Name", "DataType": "String"},
            {"Table": "Sales", "Name": "Product", "DataType": "String"},
            {"Table": "Sales", "Name": "Payment Method", "DataType": "String"},
            {"Table": "Sales", "Name": "Sales Channel", "DataType": "String"},
            {"Table": "Sales", "Name": "Quantity", "DataType": "Int64"},
            {"Table": "Sales", "Name": "Order Date", "DataType": "DateTime"},
            {"Table": "Sales", "Name": "Is Active", "DataType": "Boolean"},
            {"Table": "Stores", "Name": "Manager", "DataType": "String"},
            {"Table": "Unrelated", "Name": "Status", "DataType": "String"},
            {"Table": "Returns", "Name": "Return Reason", "DataType": "String"},
        ],
        [],
        [
            {"FromTable": "Sales", "ToTable": "Store Bridge", "IsActive": True, "CrossFilteringBehavior": "OneDirection"},
            {"FromTable": "Store Bridge", "ToTable": "Stores", "IsActive": True, "CrossFilteringBehavior": "OneDirection"},
            {"FromTable": "Sales", "ToTable": "Unrelated", "IsActive": False, "CrossFilteringBehavior": "BothDirections"},
            {"FromTable": "Returns", "ToTable": "Sales", "IsActive": True, "CrossFilteringBehavior": "OneDirection"},
        ],
    ])


def test_question_filter_schema_keeps_equality_default_and_rejects_unknown_operators():
    legacy = QuestionFilter.model_validate({"key": "city", "values": ["Delhi", "Pune"]})
    assert legacy.operator == "eq"
    condition = QuestionFilter.model_validate({"key": "city", "operator": "not_in", "values": ["Delhi", "Pune"]})
    assert condition.operator == "not_in"
    with pytest.raises(ValidationError, match="operator"):
        QuestionFilter.model_validate({"key": "city", "operator": "raw_dax", "values": ["Delhi"]})
    with pytest.raises(ValidationError, match="values"):
        QuestionFilter.model_validate({"key": "city", "operator": "contains", "values": []})
    with pytest.raises(ValidationError, match="values"):
        QuestionFilter.model_validate({"key": "city", "operator": "in", "values": ["Delhi"] * 51})


def test_gemini_schema_keeps_operators_but_omits_length_limits_from_wire_schema():
    schema = _planner_json_schema()
    condition = schema["$defs"]["QuestionFilter"]["properties"]
    assert "contains" in condition["operator"]["enum"]
    assert "maxItems" not in condition["values"]
    assert "maxItems" not in schema["$defs"]["AnalysisPlan"]["properties"]["filters"]
    assert "maxLength" not in schema["properties"]["clarification"]["anyOf"][0]


def test_unused_gemini_date_placeholders_do_not_discard_real_conditions():
    empty = {"column": None, "period": None, "n": None, "start": None, "end": None}
    payload = {"disposition": "query", "analysis": {
        "table": "Sales", "operation": "share", "metric": {"operation": "count"},
        "date_filter": empty, "comparison_periods": [empty],
    }}
    assert _parse_plan(json.dumps(payload)).analysis.comparison_periods == []
    assert _parse_plan(json.dumps(payload)).analysis.date_filter is None
    payload["analysis"]["comparison_periods"] = [{"column": "Order Date", "period": "last_year"}]
    assert _parse_plan(json.dumps(payload)).analysis.comparison_periods[0].period == "last_year"
    payload["analysis"]["operation"] = "compare"
    payload["analysis"]["comparison_periods"] = [empty]
    with pytest.raises(ValidationError, match="Provide an ISO start"):
        _parse_plan(json.dumps(payload))


@pytest.mark.parametrize("scope, disposition", [
    ({"filters": [{"key": "payment_method", "operator": "eq", "values": ["UPI"]}]}, "query"),
    ({"filters": [], "date_filter": {"period": "last_month"}}, "query"),
    ({"filters": []}, "clarify"),
])
def test_planner_resolves_missing_share_scope_or_asks_for_clarification(monkeypatch, scope, disposition):
    planner = GeminiService("test-key", "test-model", 1)
    generate = Mock(side_effect=[json.dumps({"disposition": "query", "analysis": {
        "table": "Sales", "operation": "share", "metric": {"operation": "count"},
    }}), json.dumps(scope)])
    monkeypatch.setattr(planner, "_generate", generate)
    result = planner.create_plan("What percentage of orders used UPI?", {"tables": []})
    assert result.disposition == disposition
    assert generate.call_count == 2
    if result.analysis:
        assert result.analysis.operation == "share"
        assert result.analysis.filters or result.analysis.date_filter
        assert all(isinstance(item, QuestionFilter) for item in result.analysis.filters)


@pytest.mark.parametrize("operator, values, predicate", [
    ("contains", ["Singh"], 'CONTAINSSTRING({column}, "Singh")'),
    ("not_contains", ["Singh"], 'NOT (CONTAINSSTRING({column}, "Singh"))'),
    ("starts_with", ["K"], 'LEFT(LOWER({column}), LEN(LOWER("K"))) = LOWER("K")'),
    ("ends_with", ["Lee"], 'RIGHT(LOWER({column}), LEN(LOWER("Lee"))) = LOWER("Lee")'),
    ("not_eq", ["Singh"], 'NOT ({column} IN {{"Singh"}})'),
    ("not_in", ["Singh", "Lee"], 'NOT ({column} IN {{"Singh", "Lee"}})'),
])
def test_text_operator_dax_snapshot(model, operator, values, predicate):
    column = "'Sales'[Sales Representative]"
    condition = QuestionFilter(key="sales_representative", operator=operator, values=values)
    compiled = validate_question_filters([condition], model, "Sales")
    assert build_dax(AnalysisPlan(operation="count", table="Sales"), {}, model, conditions=compiled) == (
        'EVALUATE\nCALCULATETABLE(\n    ROW("Total Records", COUNTROWS(\'Sales\')),\n    '
        f"KEEPFILTERS(FILTER(ALL({column}), {predicate.format(column=column)}))\n)"
    )


@pytest.mark.parametrize("operator, values, expression", [
    ("gt", ["500"], "{column} > 500"),
    ("gte", ["+5e2"], "{column} >= 500"),
    ("lt", ["500.25"], "{column} < 500.25"),
    ("lte", ["-10"], "{column} <= -10"),
    ("between", ["2", "6"], "{column} >= 2 && {column} <= 6"),
])
def test_numeric_operator_dax_snapshot(model, operator, values, expression):
    column = "'Sales'[Quantity]"
    condition = QuestionFilter(key=column, operator=operator, values=values)
    compiled = validate_question_filters([condition], model, "Sales")
    assert build_dax(AnalysisPlan(operation="count", table="Sales"), {}, model, conditions=compiled) == (
        'EVALUATE\nCALCULATETABLE(\n    ROW("Total Records", COUNTROWS(\'Sales\')),\n    '
        f"KEEPFILTERS(FILTER(ALL({column}), NOT ISBLANK({column}) && {expression.format(column=column)}))\n)"
    )


def test_typed_exact_literals_and_existing_treatas_compose(model):
    compiled = validate_question_filters([
        QuestionFilter(key="'Sales'[Quantity]", operator="in", values=["2", "5"]),
        QuestionFilter(key="'Sales'[Is Active]", operator="eq", values=["true"]),
        QuestionFilter(key="'Sales'[Order Date]", operator="eq", values=["2026-11-30"]),
    ], model, "Sales")
    assert build_dax(
        AnalysisPlan(operation="count", table="Sales"), {"sales_channel": ["Online"]}, model, conditions=compiled,
    ) == (
        'EVALUATE\nCALCULATETABLE(\n    ROW("Total Records", COUNTROWS(\'Sales\')),\n'
        '    TREATAS({"Online"}, \'Sales\'[Sales Channel]),\n'
        "    KEEPFILTERS(TREATAS({2, 5}, 'Sales'[Quantity])),\n"
        "    KEEPFILTERS(TREATAS({TRUE()}, 'Sales'[Is Active])),\n"
        '    KEEPFILTERS(TREATAS({dt"2026-11-30"}, \'Sales\'[Order Date]))\n)'
    )


@pytest.mark.parametrize("operator, field, values, message", [
    ("contains", "'Sales'[Quantity]", ["5"], "needs a text column"),
    ("gt", "payment_method", ["5"], "needs a numeric column"),
    ("gt", "'Sales'[Quantity]", ["500 || TRUE()"], "needs a valid number"),
    ("lte", "'Sales'[Quantity]", ["NaN"], "needs a valid number"),
    ("lte", "'Sales'[Quantity]", ["1e309"], "needs a valid number"),
    ("between", "'Sales'[Quantity]", ["1"], "exactly two"),
    ("between", "'Sales'[Quantity]", ["10", "1"], "lower bound first"),
    ("contains", "payment_method", ["UPI", "Cash"], "exactly one"),
    ("eq", "'Sales'[Order Date]", ["2026-02-29"], "needs a valid ISO date"),
    ("eq", "'Sales'[Order Date]", ["last month"], "needs a valid ISO date"),
    ("eq", "'Sales'[Order Date]", ['2026-12-01" EVALUATE'], "needs a valid ISO date"),
    ("eq", "'Sales'[Is Active]", ["yes"], "needs true or false"),
    ("eq", "unknown", ["5"], "Unknown filter field"),
    ("contains", "status", ["open"], "cannot reach"),
    ("contains", "return_reason", ["damage"], "cannot reach"),
    ("contains", "payment_method", ["__ALL__"], "specific values"),
])
def test_reject_invalid_filter_before_dax(model, operator, field, values, message):
    condition = QuestionFilter(key=field, operator=operator, values=values)
    with pytest.raises(FilterValidationError, match=message):
        validate_question_filters([condition], model, "Sales")


def test_escape_model_identifiers_dax_keywords_quotes_and_pattern_characters():
    table = "O'Brien"
    metadata = normalize_published_schema("demo", [
        [{"Name": table}], [{"Table": table, "Name": "Team] Lead", "DataType": "String"}], [], [],
    ])
    condition = QuestionFilter(key="team_lead", operator="contains", values=['" ] EVALUATE ~?*'])
    compiled = validate_question_filters([condition], metadata, table)
    dax = build_dax(AnalysisPlan(operation="count", table=table), {}, metadata, conditions=compiled)
    assert """CONTAINSSTRING('O''Brien'[Team]] Lead], \"\"\" ] EVALUATE ~~~?~*")""" in dax


def test_filters_can_reach_the_query_through_a_hidden_bridge(model):
    condition = QuestionFilter(key="manager", operator="starts_with", values=["K"])
    compiled = validate_question_filters([condition], model, "Sales")
    dax = build_dax(AnalysisPlan(operation="count", table="Sales"), {}, model, conditions=compiled)
    assert "FILTER(ALL('Stores'[Manager]), LEFT(LOWER('Stores'[Manager])" in dax


@pytest.fixture
def live_service(model, monkeypatch):
    settings = Settings(
        app_env="development",
        app_mode="live",
        gemini_api_key="test",
        gemini_model="test",
        powerbi_tenant_id="test",
        powerbi_client_id="test",
        powerbi_dataset_id="test",
        local_visual_token="a" * 32,
        distinct_values_dataset_id="test",
        distinct_values_columns={"Sales": ["Sales Representative"]},
        record_list_dataset_id="test",
        record_list_table="Sales",
        record_list_columns=["Sales Representative"],
    )
    service = chatbot_service.ChatbotService(settings)
    auth = Mock()
    auth.get_access_token.return_value = "test-token"
    planner, powerbi = Mock(), Mock()
    monkeypatch.setattr(service.metadata, "get_published_model", lambda *args: model)
    monkeypatch.setattr(chatbot_service, "AuthService", lambda *args: auth)
    monkeypatch.setattr(chatbot_service, "GeminiService", lambda *args: planner)
    monkeypatch.setattr(chatbot_service, "PowerBIService", lambda *args: powerbi)
    return service, planner, powerbi


def test_filtered_representative_list_through_chatbot_with_existing_filters(live_service):
    service, planner, powerbi = live_service
    question = "Can you give me list of sales representatives who have Singh in their names and used UPI?"
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="distinct_values", table="Sales", column="Sales Representative", limit=100,
        filters=[
            QuestionFilter(key="sales_representative", operator="contains", values=["Singh"]),
            QuestionFilter(key="payment_method", operator="eq", values=["UPI"]),
        ],
    ))
    powerbi.execute_dax.side_effect = [
        {"results": [{"tables": [{"rows": [
            {"[FilterKey]": "payment_method", "[RequestedValue]": "UPI", "[FilterValue]": "UPI", "[ExactMatch]": 1},
        ]}]}]},
        {"results": [{"tables": [{"rows": [{"Sales[Sales Representative]": "A Singh"}]}]}]},
    ]
    _, data, filters, dax = service.respond(ChatRequest(
        question=question, session_id="test", filters={"sales_channel": ["Online"]},
    ))
    assert planner.create_plan.call_args.args[0] == question
    assert "sales_representative" in planner.create_plan.call_args.args[1]["question_filter_mappings"]
    assert data == [{"Sales Representative": "A Singh"}]
    assert filters == {"sales_channel": ["Online"], "payment_method": ["UPI"]}
    lookup = powerbi.execute_dax.call_args_list[0].args[1]
    assert "'Sales'[Payment Method]" in lookup and "Singh" not in lookup
    assert dax == (
        'EVALUATE\nCALCULATETABLE(\n'
        "    TOPN(26, DISTINCT('Sales'[Sales Representative]), 'Sales'[Sales Representative], ASC),\n"
        '    TREATAS({"Online"}, \'Sales\'[Sales Channel]),\n'
        '    TREATAS({"UPI"}, \'Sales\'[Payment Method]),\n'
        "    KEEPFILTERS(FILTER(ALL('Sales'[Sales Representative]), "
        "CONTAINSSTRING('Sales'[Sales Representative], \"Singh\")))\n)\n"
        "ORDER BY 'Sales'[Sales Representative] ASC"
    )


def test_multiple_in_literals_resolve_independently_and_intersect_slicer(live_service):
    service, planner, powerbi = live_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="count", table="Sales",
        filters=[QuestionFilter(key="payment_method", operator="in", values=["creditcard", "giftcard"])],
    ))
    powerbi.execute_dax.side_effect = [
        {"results": [{"tables": [{"rows": [
            {"[FilterKey]": "payment_method", "[RequestedValue]": key, "[FilterValue]": value, "[ExactMatch]": 0}
            for key, value in [("creditcard", "Credit Card"), ("giftcard", "Gift Card")]
        ]}]}]},
        {"results": [{"tables": [{"rows": [{"[Total Records]": 7}]}]}]},
    ]
    _, rows, filters, dax = service.respond(ChatRequest(
        question="How many orders used creditcard or giftcard?", session_id="test",
        filters={"payment_method": ["Gift Card", "UPI"]},
    ))
    lookup = powerbi.execute_dax.call_args_list[0].args[1]
    assert all(f'"RequestedValue", {json.dumps(value)}' in lookup for value in ("creditcard", "giftcard"))
    assert filters == {"payment_method": ["Gift Card"]}
    assert rows == [{"[Total Records]": 7}]
    assert "TREATAS({\"Gift Card\"}, 'Sales'[Payment Method])" in dax


def test_same_column_text_match_and_report_slicer_both_reach_power_bi(live_service):
    service, planner, powerbi = live_service
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="list_records", table="Sales", select_columns=["Sales Representative"],
        filters=[QuestionFilter(key="sales_representative", operator="starts_with", values=["K"])],
    ))
    powerbi.execute_dax.return_value = {"results": [{"tables": [{"rows": []}]}]}
    _, _, _, dax = service.respond(ChatRequest(
        question="List Sales Representative where their name starts with K", session_id="test",
        filters={"sales_representative": ["A Singh", "K Singh"]},
    ))
    powerbi.execute_dax.assert_called_once()
    assert 'TREATAS({"A Singh", "K Singh"}, \'Sales\'[Sales Representative])' in dax
    assert "KEEPFILTERS(FILTER(ALL('Sales'[Sales Representative]), LEFT(" in dax


def test_unapproved_listing_is_rejected_before_queries(live_service):
    service, planner, powerbi = live_service
    service.settings.distinct_values_columns = {}
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation="distinct_values", table="Sales", column="Sales Representative",
        filters=[QuestionFilter(key="payment_method", values=["UPI"])],
    ))
    with pytest.raises(PlanValidationError, match="not approved"):
        service.respond(ChatRequest(question="List representatives paid via UPI", session_id="test"))
    powerbi.execute_dax.assert_not_called()


@pytest.mark.parametrize("operation", ["list_records", "distinct_values"])
def test_list_products_filtered_by_customer_name_with_visible_schema_policy(live_service, operation):
    service, planner, powerbi = live_service
    service.settings.record_list_table = "*"
    service.settings.record_list_columns = ["*"]
    service.settings.distinct_values_columns = {"*": ["*"]}
    output = {"select_columns": ["Product"]} if operation == "list_records" else {"column": "Product"}
    planner.create_plan.return_value = PlanningResult(disposition="query", analysis=AnalysisPlan(
        operation=operation, table="Sales", **output,
        filters=[QuestionFilter(key="customer_name", operator="contains", values=["Verma"])],
    ))
    powerbi.execute_dax.return_value = {"results": [{"tables": [{"rows": [{"Sales[Product]": "Example"}]}]}]}
    _, data, _, dax = service.respond(ChatRequest(
        question="List the products purchased by a person having Verma in their customer name",
        session_id="test",
    ))
    assert "Product" in planner.create_plan.call_args.args[1]["record_listing"]["Sales"]["columns"]
    assert data == [{"Product": "Example"}]
    assert "CONTAINSSTRING('Sales'[Customer Name], \"Verma\")" in dax
    powerbi.execute_dax.assert_called_once()


def test_clarification_names_the_unsupported_condition_without_running_dax(live_service):
    service, planner, powerbi = live_service
    explanation = "I can't filter by delivery distance because the published model has no distance field."
    planner.create_plan.return_value = PlanningResult(disposition="clarify", clarification=explanation)
    assert service.respond(ChatRequest(question="Show orders delivered within 5 km", session_id="test")) == (
        explanation, [], {}, None,
    )
    powerbi.execute_dax.assert_not_called()
