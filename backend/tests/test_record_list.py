import pytest

from app.config import Settings
from app.core.dax_builder import build_dax, build_filter_lookup
from app.core.filter_mapper import FilterValidationError, choose_filter_value, merge_question_filters
from app.core.query_validator import PlanValidationError, authorize_record_list, record_list_policy, validate_plan
from app.core.result_formatter import format_record_list
from app.schemas import AnalysisPlan, QuestionFilter


METADATA = {
    "tables": [{
        "name": "Sales",
        "columns": [
            {"name": "Customer Name", "data_type": "text"},
            {"name": "City", "data_type": "text"},
            {"name": "Product", "data_type": "text"},
            {"name": "Region", "data_type": "text"},
        ],
    }],
    "filter_mappings": {
        "product": {"table": "Sales", "column": "Product"},
        "region": {"table": "Sales", "column": "Region"},
    },
}


def demo_settings(**overrides):
    values = {
        "app_env": "development",
        "local_visual_token": "x" * 32,
        "powerbi_dataset_id": "demo",
        "record_list_dataset_id": "demo",
        "record_list_table": "Sales",
        "record_list_columns": ["Customer Name", "City"],
        "max_result_rows": 100,
    }
    return Settings(**(values | overrides))


def test_list_query_returns_only_approved_columns_with_product_filter():
    plan = AnalysisPlan(
        operation="list_records",
        table="Sales",
        select_columns=["Customer Name", "City"],
        limit=500,
        filters=[QuestionFilter(key="product", values=["iPhone 15"])],
    )
    filters = {"product": ["iPhone 15"]}
    policy = record_list_policy(demo_settings(), METADATA)
    plan = validate_plan(plan, METADATA, 20)
    limit = authorize_record_list(plan, filters, policy)
    assert limit == 25
    dax = build_dax(plan, filters, METADATA, list_limit=limit)
    assert "TOPN(26, SUMMARIZE('Sales', 'Sales'[Customer Name], 'Sales'[City])" in dax
    assert 'TREATAS({"iPhone 15"}, \'Sales\'[Product])' in dax


@pytest.mark.parametrize("context", [
    {"region": ["North"]},
    {"region": ["North", "East"], "product": ["iPhone 15"]},
])
def test_record_list_accepts_one_or_many_filters(context):
    plan = AnalysisPlan(operation="list_records", table="Sales", select_columns=["Customer Name"])
    policy = record_list_policy(demo_settings(), METADATA)
    assert authorize_record_list(plan, context, policy) == 25


def test_record_list_requires_at_least_one_filter():
    plan = AnalysisPlan(operation="list_records", table="Sales", select_columns=["Customer Name"])
    with pytest.raises(PlanValidationError, match="at least one filter"):
        authorize_record_list(plan, {}, record_list_policy(demo_settings(), METADATA))


def test_record_list_filters_must_reach_the_listed_table():
    plan = AnalysisPlan(operation="list_records", table="Sales", select_columns=["Customer Name"])
    metadata = {
        **METADATA,
        "filter_mappings": {
            **METADATA["filter_mappings"],
            "country": {"table": "Geography", "column": "Country"},
            "status": {"table": "Returns", "column": "Status"},
            "type": {"table": "Channels", "column": "Type"},
        },
        "relationships": [
            {"FromTable": "Sales", "ToTable": "Geography", "IsActive": True, "CrossFilteringBehavior": "OneDirection"},
            {"FromTable": "Returns", "ToTable": "Sales", "IsActive": True, "CrossFilteringBehavior": "OneDirection"},
            {"FromTable": "Sales", "ToTable": "Channels", "IsActive": False, "CrossFilteringBehavior": "BothDirections"},
        ],
    }
    policy = record_list_policy(demo_settings(), metadata)
    assert authorize_record_list(plan, {"country": ["UK"]}, policy) == 25
    with pytest.raises(PlanValidationError, match="status, type"):
        authorize_record_list(plan, {"region": ["North"], "status": ["Open"], "type": ["Online"]}, policy)


def test_visible_columns_without_listing_approval_are_rejected():
    plan = validate_plan(
        AnalysisPlan(operation="list_records", table="Sales", select_columns=["Product"]), METADATA, 20
    )
    with pytest.raises(PlanValidationError, match="not approved"):
        authorize_record_list(plan, {"product": ["iPhone 15"]}, record_list_policy(demo_settings(), METADATA))


def test_policy_is_disabled_without_local_unlock_or_on_another_dataset():
    assert record_list_policy(demo_settings(local_visual_token=None), METADATA) == {}
    assert record_list_policy(demo_settings(powerbi_dataset_id="different"), METADATA) == {}


def test_wildcard_record_listing_uses_visible_columns_from_each_table():
    metadata = {
        **METADATA,
        "tables": [
            *METADATA["tables"],
            {"name": "Inventory", "columns": [{"name": "Stock Count", "data_type": "int64"}]},
        ],
    }
    settings = demo_settings(record_list_table="*", record_list_columns=["*"])
    policy = record_list_policy(settings, metadata)
    assert policy["Inventory"]["columns"] == ["Stock Count"]
    assert policy["Sales"]["columns"] == ["Customer Name", "City", "Product", "Region"]
    plan = AnalysisPlan(operation="list_records", table="Sales", select_columns=["Product"], limit=100)
    assert authorize_record_list(plan, {"region"}, policy) == 25
    with pytest.raises(PlanValidationError, match="at least one filter"):
        authorize_record_list(plan, set(), policy)
    with pytest.raises(PlanValidationError, match="not approved"):
        authorize_record_list(plan.model_copy(update={"select_columns": ["Hidden Column"]}), {"region"}, policy)


def test_record_list_projects_and_limits_returned_data():
    rows = [
        {"Sales[Customer Name]": "Customer A", "Sales[City]": "City A", "Sales[Product]": "iPhone 15"},
        {"Sales[Customer Name]": "Customer B", "Sales[City]": "City B", "Sales[Product]": "iPhone 15"},
    ]
    answer, data = format_record_list(rows, "Sales", ["Customer Name", "City"], 1)
    assert "Showing 1 of multiple distinct matches." in answer
    assert "Customer A | City A" in answer
    assert "Customer B" not in answer
    assert data == [{"Customer Name": "Customer A", "City": "City A"}]


def test_product_lookup_resolves_spacing_before_applying_report_filters():
    dax = build_filter_lookup(METADATA, {"product": "iphone15"})
    assert "TOPN(2" in dax
    assert 'SUBSTITUTE(LOWER(\'Sales\'[Product]), " ", "")' in dax
    result = choose_filter_value("iphone15", [{"[FilterValue]": "iPhone 15", "[ExactMatch]": 0}], "Product")
    assert merge_question_filters({"product": ["iPhone 15"]}, {"product": [result]}, METADATA) == {
        "product": ["iPhone 15"]
    }


def test_product_lookup_prefers_exact_and_rejects_ambiguous_spacing_matches():
    other = {"[FilterValue]": "iPhone 15", "[ExactMatch]": 0}
    exact = {"[FilterValue]": "iPhone15", "[ExactMatch]": 1}
    assert choose_filter_value("iphone15", [other, exact], "Product") == "iPhone15"
    with pytest.raises(FilterValidationError, match="More than one value for Product"):
        choose_filter_value("iphone15", [other, {"[FilterValue]": "i Phone15", "[ExactMatch]": 0}], "Product")
    assert choose_filter_value("unknown", [], "Product") == "unknown"
