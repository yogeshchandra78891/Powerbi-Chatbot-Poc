from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.schemas import FilterOperator, QuestionFilter


TEXT_TYPES = {"text", "string"}
DATE_TYPES = {"date", "datetime", "date/time"}
NUMERIC_TYPES = {
    "number", "integer", "int64", "double", "decimal", "currency", "decimalnumber",
    "decimal number", "fixed decimal number", "whole number",
}
TEXT_OPERATORS = {"contains", "not_contains", "starts_with", "ends_with"}
NUMERIC_OPERATORS = {"gt", "gte", "lt", "lte", "between"}
INCLUSION_OPERATORS = {"eq", "in"}
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ISO_DATETIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}")

FilterValue = str | Decimal | date | datetime | bool


@dataclass(frozen=True)
class ValidatedQuestionFilter:
    key: str
    table: str
    column: str
    operator: FilterOperator
    values: tuple[FilterValue, ...]


class FilterValidationError(ValueError):
    pass


class FilterConflictError(ValueError):
    pass


def validate_filters(filters: dict[str, list[str]], metadata: dict) -> dict[str, list[str]]:
    mappings = metadata.get("filter_mappings", {})
    validated: dict[str, list[str]] = {}
    for key, values in filters.items():
        if key not in mappings:
            raise FilterValidationError(f"Unsupported filter: {key}")
        if not isinstance(values, list) or not values or len(values) > 50:
            raise FilterValidationError(f"Filter {key} must have between 1 and 50 values")
        cleaned = []
        for value in values:
            if not isinstance(value, str) or not value.strip() or len(value) > 250:
                raise FilterValidationError(f"Filter {key} contains an invalid value")
            if value.strip() != "__ALL__":
                cleaned.append(value.strip())
        if cleaned:
            validated[key] = list(dict.fromkeys(cleaned))
    return validated


def question_filter_mappings(metadata: dict) -> dict:
    return metadata.get("question_filter_mappings", metadata.get("filter_mappings", {}))


def filter_source_tables(table: str, metadata: dict) -> set[str]:
    sources: dict[str, set[str]] = {}
    for relationship in metadata.get("relationships", []):
        if relationship["IsActive"] is not True:
            continue
        source, target = relationship["ToTable"], relationship["FromTable"]
        direction = relationship["CrossFilteringBehavior"]
        if direction in {"OneDirection", "BothDirections"}:
            sources.setdefault(target, set()).add(source)
        if direction == "BothDirections":
            sources.setdefault(source, set()).add(target)

    reachable = {table}
    pending = [table]
    while pending:
        upstream = sources.get(pending.pop(), set()) - reachable
        reachable.update(upstream)
        pending.extend(upstream)
    return reachable


def _parse_value(value: str, kind: str, column: str) -> FilterValue:
    if kind in TEXT_TYPES:
        return value
    if kind in NUMERIC_TYPES:
        if NUMBER.fullmatch(value):
            try:
                number = Decimal(value)
                # Keep DAX literals within its finite numeric range.
                magnitude = float(number)
                if math.isfinite(magnitude) and (magnitude != 0 or number == 0):
                    return number if number else Decimal(0)
            except (InvalidOperation, OverflowError):
                pass
        raise FilterValidationError(f'Filter "{column}" needs a valid number, such as 500 or 12.50.')
    if kind in DATE_TYPES:
        try:
            if ISO_DATE.fullmatch(value):
                return date.fromisoformat(value)
            if kind != "date" and ISO_DATETIME.fullmatch(value):
                return datetime.fromisoformat(value)
        except ValueError:
            pass
        raise FilterValidationError(f'Filter "{column}" needs a valid ISO date (YYYY-MM-DD) or supported date and time.')
    if kind in {"boolean", "bool", "true/false"}:
        if value.casefold() in {"true", "false"}:
            return value.casefold() == "true"
        raise FilterValidationError(f'Filter "{column}" needs true or false.')
    raise FilterValidationError(f'The data type for "{column}" does not support filters.')


def validate_question_filters(
    question_filters: list[QuestionFilter], metadata: dict, query_table: str,
) -> list[ValidatedQuestionFilter]:
    mappings = question_filter_mappings(metadata)
    sources = filter_source_tables(query_table, metadata)
    types = {
        (table["name"], column["name"]): column["data_type"].casefold()
        for table in metadata["tables"] for column in table.get("columns", [])
    }
    requested = []
    for item in question_filters:
        if item.key not in mappings:
            raise FilterValidationError(f'Unknown filter field "{item.key}". Use a field from the published model.')
        target = mappings[item.key]
        table, column = target["table"], target["column"]
        if table not in sources:
            raise FilterValidationError(f'Filter "{column}" cannot reach "{query_table}" through active Power BI relationships.')
        kind = types.get((table, column), "")
        operator = item.operator
        if operator in TEXT_OPERATORS and kind not in TEXT_TYPES:
            raise FilterValidationError(f'Filter "{column}" needs a text column for {operator.replace("_", " ")}.')
        if operator in NUMERIC_OPERATORS and kind not in NUMERIC_TYPES:
            raise FilterValidationError(f'Filter "{column}" needs a numeric column for {operator.replace("_", " ")}.')
        if any(not value.strip() or len(value) > 250 or value.strip() == "__ALL__" for value in item.values):
            raise FilterValidationError(f'Filter "{column}" must contain specific values of at most 250 characters.')
        if operator == "between" and len(item.values) != 2:
            raise FilterValidationError(f'Filter "{column}" needs exactly two values for between.')
        if operator not in {"eq", "in", "not_in", "between"} and len(item.values) != 1:
            raise FilterValidationError(f'Filter "{column}" needs exactly one value for {operator.replace("_", " ")}.')
        values = tuple(_parse_value(value.strip(), kind, column) for value in item.values)
        if operator == "between" and values[0] > values[1]:
            raise FilterValidationError(f'Filter "{column}" needs its lower bound first.')
        requested.append(ValidatedQuestionFilter(item.key, table, column, operator, values))
    return requested


def choose_filter_value(requested: str, matches: list[dict], label: str) -> str:
    for row in matches:
        if row["[ExactMatch]"] == 1:
            return row["[FilterValue]"]
    if len(matches) == 1:
        return matches[0]["[FilterValue]"]
    if matches:
        raise FilterValidationError(f"More than one value for {label} matches that spelling. Enter the value as shown in Power BI.")
    return requested


def merge_question_filters(
    report_filters: dict[str, list[str]], requested: dict[str, list[str]], metadata: dict
) -> dict[str, list[str]]:
    merged = report_filters.copy()
    for key, values in requested.items():
        if key in merged:
            wanted = {value.casefold() for value in values}
            values = [value for value in merged[key] if value.casefold() in wanted]
            if not values:
                label = question_filter_mappings(metadata)[key]["column"]
                raise FilterConflictError(f"Your requested {label} conflicts with the active report filter. Change the filter or rephrase your question.")
        merged[key] = values
    return merged
