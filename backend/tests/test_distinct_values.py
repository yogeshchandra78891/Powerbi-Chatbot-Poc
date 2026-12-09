import pytest

from app.config import Settings
from app.core.dax_builder import build_dax, build_filter_lookup
from app.core.query_validator import PlanValidationError, authorize_distinct_values, distinct_values_policy, validate_plan
from app.schemas import AnalysisPlan
from app.services.chatbot_service import explicit_distinct_plan
from app.services.metadata_service import normalize_published_schema


def test_same_distinct_operation_uses_two_different_model_schemas():
    for table, column in [("Sales", "Payment Method"), ("Inventory", "Warehouse Zone")]:
        metadata = normalize_published_schema("demo", [[{"Name": table}], [
            {"Table": table, "Name": column, "DataType": "Text"},
        ], [], []])
        settings = Settings(
            app_env="development",
            local_visual_token="x" * 32,
            powerbi_dataset_id="demo",
            distinct_values_dataset_id="demo",
            distinct_values_columns={table: [column, "Missing Field"]},
        )
        plan = explicit_distinct_plan(f"what are the various {column} used in {table} table", metadata)
        assert plan is not None and plan.operation == "distinct_values"
        validate_plan(plan, metadata, 20)
        policy = distinct_values_policy(settings, metadata)
        assert policy == {table: [column]}
        limit = authorize_distinct_values(plan, policy, 10)
        assert limit == 10
        assert f"TOPN(11, DISTINCT('{table}'[{column}]), '{table}'[{column}], ASC)" in build_dax(
            plan, {}, metadata, list_limit=limit
        )
        with pytest.raises(PlanValidationError, match="not approved"):
            authorize_distinct_values(plan, {}, 10)
        assert distinct_values_policy(settings.model_copy(update={"powerbi_dataset_id": "other"}), metadata) == {}


def test_matching_column_names_use_qualified_filter_keys():
    metadata = normalize_published_schema("demo", [
        [{"Name": "Customer"}, {"Name": "Warehouse"}],
        [{"Table": table, "Name": "City", "DataType": "Text"} for table in ("Customer", "Warehouse")],
        [],
        [],
    ])
    assert set(metadata["filter_mappings"]) == {"customer__city", "warehouse__city"}
    lookup = build_filter_lookup(metadata, {"customer__city": "NewYork", "warehouse__city": "NewDelhi"})
    assert "UNION(" in lookup
    assert "'Customer'[City]" in lookup and "'Warehouse'[City]" in lookup


def test_wildcard_distinct_listing_includes_all_visible_column_types():
    metadata = normalize_published_schema("demo", [
        [{"Name": "Sales"}, {"Name": "Inventory"}],
        [
            {"Table": "Sales", "Name": "Product", "DataType": "String"},
            {"Table": "Sales", "Name": "Order Date", "DataType": "DateTime"},
            {"Table": "Inventory", "Name": "Stock", "DataType": "Int64"},
        ],
        [],
        [],
    ])
    settings = Settings(
        app_env="development", local_visual_token="x" * 32,
        powerbi_dataset_id="demo", distinct_values_dataset_id="demo",
        distinct_values_columns={"*": ["*"]},
    )
    policy = distinct_values_policy(settings, metadata)
    assert policy == {"Sales": ["Product", "Order Date"], "Inventory": ["Stock"]}
    plan = AnalysisPlan(operation="distinct_values", table="Inventory", column="Stock")
    assert authorize_distinct_values(plan, policy, 100) == 25
    settings.distinct_values_columns["Sales"] = ["Product"]
    assert distinct_values_policy(settings, metadata)["Sales"] == ["Product"]
