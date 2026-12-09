import pytest

from app.core.dax_builder import build_dax
from app.core.query_validator import PlanValidationError, validate_plan
from app.core.rank_intent import explicit_rank_plan
from app.core.result_formatter import format_ranked_results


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
