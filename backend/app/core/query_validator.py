from __future__ import annotations

from collections.abc import Collection

from app.config import Settings
from app.core.date_resolver import resolve_date_column
from app.core.filter_mapper import DATE_TYPES, NUMERIC_TYPES, filter_source_tables, question_filter_mappings
from app.schemas import AnalysisPlan, MetricSpec


class PlanValidationError(ValueError):
    pass


SCALAR_OPERATIONS = {"count", "sum", "average", "minimum", "maximum", "distinct_count", "measure"}
GROUP_OPERATIONS = {"group_by", "top_n", "bottom_n"}
CALCULATION_OPERATIONS = {"compare", "share", "ratio"}


def _require_numeric(column: str | None, columns: dict[str, str]) -> None:
    if columns.get(column) not in NUMERIC_TYPES:
        raise PlanValidationError(
            f'The published Power BI column "{column}" is {columns.get(column, "non-numeric")}. '
            "This calculation needs a numeric column. If you changed the type in Desktop, publish the updated model."
        )


def _validate_metric(metric: MetricSpec, columns: dict[str, str], measures: set[str]) -> None:
    if metric.operation == "measure":
        if metric.measure_name not in measures or metric.column is not None:
            raise PlanValidationError("Select a verified Power BI measure without a separate column.")
        return
    if metric.measure_name is not None:
        raise PlanValidationError("Use the measure operation for a named Power BI measure.")
    if metric.operation == "count" and metric.column is None:
        return
    if metric.column not in columns:
        raise PlanValidationError("Select a verified column for the requested metric.")
    if metric.operation in {"sum", "average", "minimum", "maximum"}:
        _require_numeric(metric.column, columns)


def _validate_calculation(plan: AnalysisPlan, columns: dict[str, str], measures: set[str]) -> AnalysisPlan:
    if plan.metric is None:
        raise PlanValidationError("Select the metric to calculate.")
    if plan.column is not None or plan.measure_name is not None:
        raise PlanValidationError("Put the column or measure for this calculation inside metric.")
    _validate_metric(plan.metric, columns, measures)
    if plan.operation == "ratio":
        if plan.denominator is None:
            raise PlanValidationError("Select a denominator metric for this ratio.")
        _validate_metric(plan.denominator, columns, measures)
    elif plan.denominator is not None:
        raise PlanValidationError("A separate denominator is available for ratios.")
    if plan.operation == "share" and not (plan.filters or plan.date_filter):
        raise PlanValidationError("Specify which values or dates the share should include.")
    if plan.operation != "compare":
        if plan.comparison_key or plan.comparison_values or plan.comparison_periods:
            raise PlanValidationError("Comparison groups are available for comparisons.")
        return plan
    if plan.comparison_periods:
        if plan.comparison_key or plan.comparison_values or len(plan.comparison_periods) != 2:
            raise PlanValidationError("Provide two date periods or at least two values of one field.")
        periods = [
            period.model_copy(update={"column": resolve_date_column(period.column, columns)})
            for period in plan.comparison_periods
        ]
        if periods[0].column != periods[1].column:
            raise PlanValidationError("Compare both periods using the same date column.")
        return plan.model_copy(update={"comparison_periods": periods})
    if not plan.comparison_key or len(plan.comparison_values) < 2:
        raise PlanValidationError("Provide a field and at least two comparison values.")
    return plan


def _local_listing_allowed(settings: Settings, dataset_id: str | None) -> bool:
    return (
        settings.app_env == "development"
        and settings.local_visual_token is not None
        and bool(dataset_id)
        and settings.powerbi_dataset_id == dataset_id
        and settings.max_result_rows > 0
    )


def _visible_listing_fields(table: dict, configured: list[str]) -> list[str]:
    visible = [column["name"] for column in table.get("columns", [])]
    if "*" in configured:
        return visible
    return list(dict.fromkeys(name for name in configured if name in visible))


def distinct_values_policy(settings: Settings, metadata: dict) -> dict[str, list[str]]:
    if not _local_listing_allowed(settings, settings.distinct_values_dataset_id):
        return {}
    fields = {}
    for table in metadata.get("tables", []):
        name = table["name"]
        configured = settings.distinct_values_columns.get(name, settings.distinct_values_columns.get("*", []))
        allowed = _visible_listing_fields(table, configured)
        if allowed:
            fields[name] = allowed
    return fields


def authorize_distinct_values(plan: AnalysisPlan, policy: dict[str, list[str]], max_result_rows: int) -> int:
    if plan.column not in policy.get(plan.table, []):
        raise PlanValidationError("This field is not approved for listing distinct values.")
    if plan.limit is not None and plan.limit < 1:
        raise PlanValidationError("The number of values to list must be at least one.")
    maximum = min(25, max_result_rows)
    return min(plan.limit or maximum, maximum)


def record_list_policy(settings: Settings, metadata: dict) -> dict[str, dict]:
    if not _local_listing_allowed(settings, settings.record_list_dataset_id):
        return {}
    policies = {}
    limit = min(25, settings.max_result_rows)
    for table in metadata.get("tables", []):
        name = table["name"]
        if settings.record_list_table not in {"*", name}:
            continue
        fields = _visible_listing_fields(table, settings.record_list_columns)
        if not fields:
            continue
        source_tables = filter_source_tables(name, metadata)
        filter_columns = {
            key: mapping["column"] for key, mapping in question_filter_mappings(metadata).items()
            if mapping["table"] in source_tables
        }
        policies[name] = {"columns": fields, "filter_columns": filter_columns, "max_rows": limit}
    return policies


def authorize_record_list(
    plan: AnalysisPlan, filter_keys: Collection[str], policies: dict[str, dict], *, has_date_filter: bool = False,
) -> int:
    policy = policies.get(plan.table)
    if policy is None:
        raise PlanValidationError("Listing individual records is disabled for this model or session.")
    if not set(plan.select_columns).issubset(policy["columns"]):
        raise PlanValidationError("One or more requested fields are not approved for listing.")
    active_keys = set(filter_keys)
    if not active_keys and not has_date_filter:
        raise PlanValidationError("Specify at least one filter in your question or select a report filter before listing records.")
    if unsupported := active_keys - policy["filter_columns"].keys():
        labels = ", ".join(key.replace("_", " ") for key in sorted(unsupported))
        raise PlanValidationError(f"These filters do not reach the requested table through active Power BI relationships: {labels}.")
    if plan.limit is not None and plan.limit < 1:
        raise PlanValidationError("The number of records to list must be at least one.")
    return min(plan.limit or policy["max_rows"], policy["max_rows"])


def _normalize_group_metric(plan: AnalysisPlan) -> AnalysisPlan:
    metric = plan.metric
    if metric is None:
        return plan
    if metric.operation == "measure" or metric.measure_name is not None:
        raise PlanValidationError("Use a column and an aggregation for this grouping or ranking.")
    if (
        plan.column is not None and metric.column is not None and plan.column != metric.column
    ) or (plan.aggregation is not None and plan.aggregation != metric.operation):
        raise PlanValidationError("Select one consistent metric for this grouping or ranking.")
    return plan.model_copy(update={
        "column": plan.column if plan.column is not None else metric.column,
        "aggregation": metric.operation,
        "metric": None,
    })


def _validate_group(plan: AnalysisPlan, columns: dict[str, str], max_top_n: int) -> None:
    dimensions = plan.dimensions
    maximum = 3 if plan.operation == "group_by" else 1
    if not 1 <= len(dimensions) <= maximum or len(set(dimensions)) != len(dimensions):
        raise PlanValidationError(f"This operation needs between one and {maximum} different grouping fields.")
    if not set(dimensions).issubset(columns):
        raise PlanValidationError("The requested dimension is not available in this semantic model.")
    if plan.dimension_column is not None and dimensions[0] != plan.dimension_column:
        raise PlanValidationError("The two grouping field settings must agree on the first field.")
    aggregation = plan.group_aggregation
    if aggregation != "count" and not plan.column:
        raise PlanValidationError("This aggregation requires a verified metric column.")
    if aggregation in {"sum", "average"}:
        _require_numeric(plan.column, columns)
    if aggregation in {"minimum", "maximum"} and columns.get(plan.column) not in NUMERIC_TYPES | DATE_TYPES:
        raise PlanValidationError("Minimum and maximum grouping require a numeric or date column.")
    if plan.operation in {"top_n", "bottom_n"} and (not plan.limit or not 1 <= plan.limit <= max_top_n):
        raise PlanValidationError(f"Top and bottom queries must use a limit between 1 and {max_top_n}.")


def validate_plan(plan: AnalysisPlan, metadata: dict, max_top_n: int) -> AnalysisPlan:
    table = next((item for item in metadata.get("tables", []) if item["name"] == plan.table), None)
    if not table:
        raise PlanValidationError("The requested table is not available in this semantic model.")
    columns = {item["name"]: item.get("data_type", "").casefold() for item in table.get("columns", [])}
    measures = {item["name"] for item in table.get("measures", [])}
    if plan.operation in GROUP_OPERATIONS:
        plan = _normalize_group_metric(plan)
    if plan.operation in CALCULATION_OPERATIONS:
        plan = _validate_calculation(plan, columns, measures)
    elif plan.metric is not None or plan.denominator is not None or plan.comparison_key or plan.comparison_values or plan.comparison_periods:
        raise PlanValidationError("Metric and comparison settings require a comparison, share, or ratio.")
    if plan.column and plan.column not in columns:
        raise PlanValidationError("The requested column is not available in this semantic model.")
    if plan.operation in GROUP_OPERATIONS:
        _validate_group(plan, columns, max_top_n)
    elif plan.dimensions or plan.aggregation is not None:
        raise PlanValidationError("Grouping fields and aggregation apply to grouped or ranked queries.")
    if plan.operation in {"sum", "average", "minimum", "maximum", "distinct_count", "distinct_values"} and not plan.column:
        raise PlanValidationError("This operation requires a verified column.")
    if plan.operation in {"sum", "average"}:
        _require_numeric(plan.column, columns)
    if plan.operation == "measure" and plan.measure_name not in measures:
        raise PlanValidationError("The requested measure is not available in this semantic model.")
    if plan.operation == "list_records":
        if not plan.select_columns or len(set(plan.select_columns)) != len(plan.select_columns):
            raise PlanValidationError("Select at least one field and list each field only once.")
        if not set(plan.select_columns).issubset(columns):
            raise PlanValidationError("One or more requested fields are not available in this semantic model.")
    if plan.date_filter is not None:
        requested_date = plan.date_filter.column if plan.date_filter.column is not None else plan.date_column
        column = resolve_date_column(requested_date, columns)
        plan = plan.model_copy(update={"date_filter": plan.date_filter.model_copy(update={"column": column})})
    if plan.time_grain is not None:
        if plan.operation not in SCALAR_OPERATIONS:
            raise PlanValidationError("A date trend needs a single count, calculation, or measure.")
        column = plan.date_column if plan.date_column is not None else (plan.date_filter.column if plan.date_filter else None)
        plan = plan.model_copy(update={"date_column": resolve_date_column(column, columns)})
    elif plan.date_column is not None:
        raise PlanValidationError("Use date_column for a trend or put the column inside date_filter.")
    return plan
