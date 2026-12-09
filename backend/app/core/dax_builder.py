from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core.date_resolver import DateRange
from app.core.filter_mapper import (
    INCLUSION_OPERATORS,
    FilterValue,
    ValidatedQuestionFilter,
    question_filter_mappings,
)
from app.core.query_validator import CALCULATION_OPERATIONS, GROUP_OPERATIONS
from app.schemas import AnalysisPlan, MetricSpec, TimeGrain

AGGREGATE_FUNCTIONS = {"sum": "SUM", "average": "AVERAGE", "minimum": "MIN", "maximum": "MAX"}
SCALAR_FUNCTIONS = {**AGGREGATE_FUNCTIONS, "distinct_count": "DISTINCTCOUNT"}
COMPARISONS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def _identifier(value: str) -> str:
    return value.replace("'", "''")


def _column(table: str, column: str) -> str:
    return f"'{_identifier(table)}'[{column.replace(']', ']]')}]"


def _string(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _literal(value: FilterValue) -> str:
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, bool):
        return "TRUE()" if value else "FALSE()"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return f'dt"{value.isoformat()}"'
    raise ValueError("The filter value must be validated before writing DAX.")


def _treatas(column: str, values: list[str]) -> str:
    return f"TREATAS({{{', '.join(values)}}}, {column})"


def _date(value: date) -> str:
    return f"DATE({value.year},{value.month},{value.day})"


def _date_expression(column: str, start: str, end: str) -> str:
    return f"KEEPFILTERS(FILTER(ALL({column}), {column} >= {start} && {column} < {end}))"


def _resolved_date_expression(table: str, window: DateRange) -> str:
    return _date_expression(_column(table, window.column), _date(window.start), _date(window.end))


def _scalar_expression(table: str, operation: str, column: str | None, measure: str | None) -> str:
    if operation == "count":
        if column is not None:
            return f"COUNTA({_column(table, column)})"
        return f"COUNTROWS('{_identifier(table)}')"
    if operation == "measure" and measure:
        return f"[{measure.replace(']', ']]')}]"
    if operation in SCALAR_FUNCTIONS and column:
        return f"{SCALAR_FUNCTIONS[operation]}({_column(table, column)})"
    raise ValueError("A scalar metric requires a validated operation and field.")


def _metric(table: str, metric: MetricSpec) -> str:
    return _scalar_expression(table, metric.operation, metric.column, metric.measure_name)


def _comparison_query(metric: str, cases: list[tuple[str, str]]) -> str:
    if len(cases) < 2:
        raise ValueError("A comparison requires at least two validated groups or periods.")
    variables = []
    rows = []
    for index, (label, condition) in enumerate(cases, start=1):
        value = f"ComparisonValue{index}"
        variables.append(f"VAR {value} = CALCULATE({metric}, {condition})")
        difference = f"({value} - ComparisonValue1)"
        has_values = f"NOT ISBLANK({value}) && NOT ISBLANK(ComparisonValue1)"
        rows.append(
            f'ROW("Order", {index}, "Comparison", {_string(label)}, "Value", {value}, '
            f'"Difference", IF({has_values}, {difference}), '
            f'"Percent Difference", IF({has_values}, DIVIDE({difference}, ABS(ComparisonValue1)) * 100))'
        )
    return "\n".join(variables) + "\nRETURN UNION(\n    " + ",\n    ".join(rows) + "\n)"


def _calculation_query(
    plan: AnalysisPlan, question_filters: list[str],
    comparison: ValidatedQuestionFilter | None, periods: list[DateRange],
) -> tuple[str, str]:
    if plan.metric is None:
        raise ValueError("Calculations require a validated metric.")
    metric = _metric(plan.table, plan.metric)
    if plan.operation == "share":
        if not question_filters:
            raise ValueError("A share requires a question filter for the numerator.")
        numerator = f"CALCULATE({metric}, {', '.join(question_filters)})"
        return f'ROW("Percentage", DIVIDE(COALESCE({numerator}, 0), {metric}) * 100)', ""
    if plan.operation == "ratio":
        if plan.denominator is None:
            raise ValueError("Ratios require a validated denominator.")
        return f'ROW("Ratio", DIVIDE({metric}, {_metric(plan.table, plan.denominator)}))', ""
    if plan.metric.operation in {"count", "distinct_count"}:
        metric = f"COALESCE({metric}, 0)"
    if comparison is not None:
        column = _column(comparison.table, comparison.column)
        cases = [
            (label.strip(), f"KEEPFILTERS({_treatas(column, [_literal(value)])})")
            for label, value in zip(plan.comparison_values, comparison.values, strict=True)
        ]
    else:
        cases = [(period.description(), _resolved_date_expression(plan.table, period)) for period in periods]
    return _comparison_query(metric, cases), "\nORDER BY [Order] ASC"


def _trend_query(column: str, grain: TimeGrain, metric: str, row_limit: int) -> str:
    day = f"DATE(YEAR({column}), MONTH({column}), DAY({column}))"
    anchors = {
        "day": day,
        "week": f"{day} - WEEKDAY({column}, 2) + 1",
        "month": f"DATE(YEAR({column}), MONTH({column}), 1)",
        "quarter": f"DATE(YEAR({column}), 3 * INT((MONTH({column}) - 1) / 3) + 1, 1)",
        "year": f"DATE(YEAR({column}), 1, 1)",
    }
    end = {
        "day": "PeriodStart + 1", "week": "PeriodStart + 7", "month": "EDATE(PeriodStart, 1)",
        "quarter": "EDATE(PeriodStart, 3)", "year": "EDATE(PeriodStart, 12)",
    }[grain]
    periods = f'DISTINCT(SELECTCOLUMNS(FILTER(VALUES({column}), NOT ISBLANK({column})), "Period", {anchors[grain]}))'
    expression = _date_expression(column, "PeriodStart", end)
    return (
        f'TOPN({row_limit + 1}, ADDCOLUMNS({periods}, "Total", '
        f"VAR PeriodStart = [Period] RETURN CALCULATE({metric}, {expression})), [Period], ASC)"
    )


def _group_query(plan: AnalysisPlan, row_limit: int) -> tuple[str, str]:
    dimensions = [_column(plan.table, name) for name in plan.dimensions]
    metric = _scalar_expression(plan.table, plan.group_aggregation, plan.column, None)
    grouped = f'SUMMARIZECOLUMNS({", ".join(dimensions)}, "Total", {metric})'
    if plan.operation == "group_by":
        size = row_limit + 1
        direction = plan.sort_direction.upper()
    else:
        size = min(plan.limit or row_limit, row_limit + 1)
        direction = "DESC" if plan.operation == "top_n" else "ASC"
    order = [("[Total]", direction), *((column, "ASC") for column in dimensions)]
    query = f"TOPN({size}, {grouped}, " + ", ".join(f"{name}, {sort}" for name, sort in order) + ")"
    order_by = "\nORDER BY " + ", ".join(f"{name} {sort}" for name, sort in order)
    return query, order_by


def _question_filter_expression(condition: ValidatedQuestionFilter) -> str:
    column = _column(condition.table, condition.column)
    operator = condition.operator
    values = [_literal(value) for value in condition.values]
    if operator in INCLUSION_OPERATORS:
        return f"KEEPFILTERS({_treatas(column, values)})"
    if operator in {"not_eq", "not_in"}:
        predicate = f"NOT ({column} IN {{{', '.join(values)}}})"
    elif operator in {"contains", "not_contains"}:
        value = condition.values[0]
        # CONTAINSSTRING treats *, ? and ~ as pattern characters.
        if not isinstance(value, str):
            raise ValueError("A contains filter requires a validated text value.")
        escaped = _string(value.replace("~", "~~").replace("*", "~*").replace("?", "~?"))
        predicate = f"CONTAINSSTRING({column}, {escaped})"
        if operator == "not_contains":
            predicate = f"NOT ({predicate})"
    elif operator in {"starts_with", "ends_with"}:
        function = "LEFT" if operator == "starts_with" else "RIGHT"
        value = f"LOWER({values[0]})"
        predicate = f"{function}(LOWER({column}), LEN({value})) = {value}"
    elif operator == "between":
        predicate = f"NOT ISBLANK({column}) && {column} >= {values[0]} && {column} <= {values[1]}"
    else:
        predicate = f"NOT ISBLANK({column}) && {column} {COMPARISONS[operator]} {values[0]}"
    return f"KEEPFILTERS(FILTER(ALL({column}), {predicate}))"


def _filter_expressions(
    filters: dict[str, list[str]], metadata: dict,
) -> list[str]:
    mappings = question_filter_mappings(metadata)
    expressions = []
    for name, values in filters.items():
        mapping = mappings[name]
        expressions.append(_treatas(_column(mapping["table"], mapping["column"]), [_string(value) for value in values]))
    return expressions


def build_filter_lookup(metadata: dict, values: dict[str, str | list[str]]) -> str:
    mappings = question_filter_mappings(metadata)
    searches = []
    for key, terms in values.items():
        mapping = mappings[key]
        column = _column(mapping["table"], mapping["column"])
        normalized_column = f'SUBSTITUTE(SUBSTITUTE(LOWER({column}), " ", ""), "-", "")'
        for value in [terms] if isinstance(terms, str) else terms:
            literal = _string(value)
            normalized_value = f'SUBSTITUTE(SUBSTITUTE(LOWER({literal}), " ", ""), "-", "")'
            searches.append(
                "TOPN(2, SELECTCOLUMNS(\n"
                f"    FILTER(VALUES({column}), NOT ISBLANK({column}) && {normalized_column} = {normalized_value}),\n"
                f'    "FilterKey", {_string(key)}, "FilterValue", {column}, "ExactMatch", IF({column} = {literal}, 1, 0),\n'
                f'    "RequestedValue", {literal}\n'
                "), [ExactMatch], DESC, [FilterValue], ASC)"
            )
    if not searches:
        raise ValueError("Filter lookup requires at least one filter value.")
    query = searches[0] if len(searches) == 1 else "UNION(\n" + ",\n".join(searches) + "\n)"
    return "EVALUATE\n" + query


def build_dax(
    plan: AnalysisPlan, filters: dict[str, list[str]], metadata: dict, *,
    list_limit: int | None = None, conditions: list[ValidatedQuestionFilter] | None = None,
    date_range: DateRange | None = None, row_limit: int = 100,
    comparison: ValidatedQuestionFilter | None = None, comparison_periods: list[DateRange] | None = None,
) -> str:
    table = f"'{_identifier(plan.table)}'"
    order_by = ""
    if plan.date_filter is not None and date_range is None:
        raise ValueError("Date filters must be resolved before building DAX.")
    question_filters = [_question_filter_expression(condition) for condition in conditions or []]
    if date_range:
        question_filters.append(_resolved_date_expression(plan.table, date_range))
    if plan.time_grain is not None:
        if plan.date_column is None:
            raise ValueError("A date trend requires a validated date column.")
        metric = _scalar_expression(plan.table, plan.operation, plan.column, plan.measure_name)
        query = _trend_query(_column(plan.table, plan.date_column), plan.time_grain, metric, row_limit)
        order_by = "\nORDER BY [Period] ASC"
    elif plan.operation in CALCULATION_OPERATIONS:
        query, order_by = _calculation_query(plan, question_filters, comparison, comparison_periods or [])
    elif plan.operation == "count":
        query = 'ROW("Total Records", COUNTROWS(' + table + '))'
    elif plan.operation == "measure":
        measure_name = plan.measure_name or ""
        escaped_measure = measure_name.replace("]", "]]")
        query = f'ROW("{measure_name.replace(chr(34), chr(34) * 2)}", [{escaped_measure}])'
    elif plan.operation in {"sum", "average", "minimum", "maximum", "distinct_count"}:
        functions = {"sum": "SUM", "average": "AVERAGE", "minimum": "MIN", "maximum": "MAX", "distinct_count": "DISTINCTCOUNT"}
        label = f"{functions[plan.operation].title()} of {plan.column}"
        query = f'ROW("{label}", {functions[plan.operation]}({_column(plan.table, plan.column or "")}))'
    elif plan.operation in GROUP_OPERATIONS:
        query, order_by = _group_query(plan, row_limit)
    elif plan.operation == "list_records":
        if list_limit is None or not (filters or conditions or date_range):
            raise ValueError("A record list requires validated filters and a row limit.")
        columns = [_column(plan.table, column) for column in plan.select_columns]
        order = ", ".join(f"{column}, ASC" for column in columns)
        query = f"TOPN({list_limit + 1}, SUMMARIZE({table}, {', '.join(columns)}), {order})"
        order_by = "\nORDER BY " + ", ".join(f"{column} ASC" for column in columns)
    elif plan.operation == "distinct_values":
        if list_limit is None or plan.column is None:
            raise ValueError("Listing distinct values requires an approved column and row limit.")
        column = _column(plan.table, plan.column)
        query = f"TOPN({list_limit + 1}, DISTINCT({column}), {column}, ASC)"
        order_by = f"\nORDER BY {column} ASC"
    else:
        raise ValueError("The operation has no DAX template.")
    expressions = _filter_expressions(filters, metadata)
    if plan.operation != "share":
        expressions.extend(question_filters)
    if expressions:
        query = f"CALCULATETABLE(\n    {query},\n    " + ",\n    ".join(expressions) + "\n)"
    return "EVALUATE\n" + query + order_by
