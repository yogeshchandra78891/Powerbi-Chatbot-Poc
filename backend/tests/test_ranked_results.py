import pytest

from app.core.dax_builder import build_dax
from app.core.query_validator import PlanValidationError, validate_plan
from app.core.rank_intent import explicit_rank_plan
from app.core.result_formatter import format_ranked_results
from app.schemas import AnalysisPlan, MetricSpec, QuestionFilter


def example_model(metric_type):
    return {"tables": [{"name": "Inventory", "columns": [
        {"name": "Warehouse", "data_type": "text"},
        {"name": "Unit Cost (USD)", "data_type": metric_type},
    ]}], "filter_mappings": {}}


def test_rank_validates_currency_and_emits_an_ordered_list():
    metadata = example_model("Fixed Decimal Number")
    plan = explicit_rank_plan("Give top 2 Warehouse by average Unit Cost (USD)", metadata)
    assert plan is not None and plan.rank_aggregation == "average"
    validate_plan(plan, metadata, 20)
    query = build_dax(plan, {}, metadata)
    assert "AVERAGE('Inventory'[Unit Cost (USD)])" in query
    assert "[Total], DESC, 'Inventory'[Warehouse], ASC)" in query
    assert query.endswith("ORDER BY [Total] DESC, 'Inventory'[Warehouse] ASC")
    answer = format_ranked_results(plan, [{"Inventory[Warehouse]": "East", "[Total]": 1250.25}])
    assert answer == "Top 1 by Average of Unit Cost (USD)\n1. East | 1,250.25"


def test_rank_reports_that_the_published_column_is_still_text():
    metadata = example_model("Text")
    plan = explicit_rank_plan("show bottom 10 Warehouse by Unit Cost (USD)", metadata)
    assert plan is not None and plan.operation == "bottom_n" and plan.rank_aggregation == "sum"
    with pytest.raises(PlanValidationError, match=r'published Power BI column "Unit Cost \(USD\)" is text'):
        validate_plan(plan, metadata, 20)


def test_highest_product_sales_returns_one_product_and_its_total():
    metadata = {"tables": [{"name": "Sales", "columns": [
        {"name": "Product", "data_type": "text"},
        {"name": "Sales Amount (USD)", "data_type": "currency"},
    ]}]}
    plan = explicit_rank_plan(
        "Can you tell me which product has highest sales amount in usd and list down its sales amount?",
        metadata,
    )
    assert plan is not None
    assert plan.operation == "top_n" and plan.limit == 1
    validated = validate_plan(plan, metadata, 20)
    assert validated.dimensions == ["Product"]
    assert validated.column == "Sales Amount (USD)" and validated.group_aggregation == "sum"
    assert "TOPN(1, SUMMARIZECOLUMNS('Sales'[Product], \"Total\", SUM('Sales'[Sales Amount (USD)]))" in build_dax(validated, {}, metadata)


def test_highest_or_lowest_parser_does_not_drop_another_field_or_filter():
    metadata = example_model("currency")
    plan = explicit_rank_plan("Which warehouse has the lowest unit cost in USD?", metadata)
    assert plan is not None and plan.operation == "bottom_n" and plan.limit == 1
    assert explicit_rank_plan("Which warehouse has lowest unit cost in USD and show its city?", metadata) is None
    assert explicit_rank_plan("Which warehouse has lowest unit cost in USD online?", metadata) is None


def test_rank_normalizes_a_nested_column_metric_and_keeps_its_filters():
    metadata = example_model("currency")
    source = AnalysisPlan(
        operation="top_n", table="Inventory", dimension_columns=["Warehouse"], limit=1,
        metric=MetricSpec(operation="average", column="Unit Cost (USD)"),
        filters=[QuestionFilter(key="region", values=["West"])],
    )
    validated = validate_plan(source, metadata, 20)
    assert validated.metric is None and validated.group_aggregation == "average"
    assert validated.filters == source.filters
    assert "AVERAGE('Inventory'[Unit Cost (USD)])" in build_dax(validated, {}, metadata)
    with pytest.raises(PlanValidationError, match="one consistent metric"):
        validate_plan(source.model_copy(update={"aggregation": "maximum"}), metadata, 20)
