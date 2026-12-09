import pytest

from app.core.dax_builder import build_dax
from app.core.query_validator import PlanValidationError, validate_plan
from app.core.record_intent import explicit_record_list_plan
from app.services.metadata_service import normalize_published_schema


def catalog(table, columns):
    return normalize_published_schema("demo", [
        [{"Name": table}],
        [{"Name": name, "Table": table, "DataType": "Text"} for name in columns],
        [],
        [],
    ])


@pytest.mark.parametrize("question", [
    "can you list down the customer name who have product as tablet 10 inch, city as chandigarh and sales channel as online",
    'List Customer Name from the Sales table where Product = "tablet 10 inch", City = "chandigarh", and Sales Channel = "online".',
])
def test_return_column_is_separate_from_all_three_conditions(question):
    model = catalog("Sales", ["Customer Name", "Product", "City", "Sales Channel"])
    plan = explicit_record_list_plan(question, model, "Sales")
    assert plan is not None
    assert validate_plan(plan, model, 20).select_columns == ["Customer Name"]
    requested = {item.key: item.values for item in plan.filters}
    assert requested == {"product": ["tablet 10 inch"], "city": ["chandigarh"], "sales_channel": ["online"]}
    dax = build_dax(plan, requested, model, list_limit=25)
    assert "SUMMARIZE('Sales', 'Sales'[Customer Name])" in dax
    for label in ("Product", "City", "Sales Channel"):
        assert f"'Sales'[{label}])" in dax


def test_filter_parser_works_with_unrelated_model_and_quoted_conjunction():
    model = catalog("Inventory", ["SKU", "Department", "Warehouse Zone"])
    plan = explicit_record_list_plan(
        'List SKU from Inventory where Department = "Research and Development" and Warehouse Zone = "North".',
        model,
        "Inventory",
    )
    assert plan is not None
    assert plan.select_columns == ["SKU"]
    assert {item.key: item.values for item in plan.filters} == {
        "department": ["Research and Development"], "warehouse_zone": ["North"],
    }


@pytest.mark.parametrize("table, columns, question, projection, key, value", [
    ("Sales", ["Customer Name", "Region"], "give me the names of the customer who are from north region",
     "Customer Name", "region", "north"),
    ("Facilities", ["Warehouse Name", "Delivery Zone"], "show me the names of the warehouses that are from West delivery zone",
     "Warehouse Name", "delivery_zone", "West"),
])
def test_natural_name_and_filter_phrasing_uses_model_fields(table, columns, question, projection, key, value):
    model = catalog(table, columns)
    plan = explicit_record_list_plan(question, model, table)
    assert plan is not None
    assert plan.select_columns == [projection]
    assert {item.key: item.values for item in plan.filters} == {key: [value]}


def test_an_unknown_filter_cannot_be_dropped_from_a_list_request():
    model = catalog("Inventory", ["SKU", "Department"])
    with pytest.raises(PlanValidationError, match="Address"):
        explicit_record_list_plan(
            "List SKU from Inventory where Department is Retail and Address is London", model, "Inventory"
        )
