from __future__ import annotations

import re

from app.schemas import AnalysisPlan

RANK_REQUEST = re.compile(
    r"(?:(?:can|could|would) you )?(?:(?:give|show|list)(?: me)? )?(?:the )?"
    r"(?P<direction>top|bottom) (?P<limit>[0-9]{1,4}) (?P<group>.+?) by (?P<metric>.+)",
    re.IGNORECASE,
)
SUPERLATIVE_REQUEST = re.compile(
    r"(?:(?:can|could|would) you (?:tell|show|give) me )?"
    r"(?:which|what) (?P<group>.+?) (?:has|had) (?:the )?"
    r"(?P<direction>highest|lowest) (?P<metric>.+)",
    re.IGNORECASE,
)
DISPLAY_REQUEST = re.compile(
    r"(?P<metric>.+?) and (?:list(?: down)?|show|give(?: me)?) (?:its |the )?(?P<display>.+)",
    re.IGNORECASE,
)
FIELD_WITH_UNIT = re.compile(r"(?P<field>.+?)\s*\((?P<unit>[^()]+)\)$")
AGGREGATIONS = {
    "sum of ": "sum", "total ": "sum", "average ": "average", "avg ": "average",
    "highest ": "maximum", "maximum ": "maximum", "lowest ": "minimum", "minimum ": "minimum",
}


def _metric_column(label: str, columns: dict[str, str]) -> str | None:
    if label in columns:
        return columns[label]
    alternatives = []
    for name, column in columns.items():
        unit = FIELD_WITH_UNIT.fullmatch(name)
        if unit and label == f'{unit["field"]} in {unit["unit"]}':
            alternatives.append(column)
    return alternatives[0] if len(alternatives) == 1 else None


def explicit_rank_plan(question: str, metadata: dict) -> AnalysisPlan | None:
    text = question.strip().rstrip(".?!")
    rank = RANK_REQUEST.fullmatch(text)
    match = rank or SUPERLATIVE_REQUEST.fullmatch(text)
    if not match:
        return None
    group = match["group"].strip().casefold()
    metric = match["metric"].strip().casefold()
    limit = int(rank["limit"]) if rank else 1
    display = DISPLAY_REQUEST.fullmatch(metric)
    if display:
        metric = display["metric"]
    plans = []
    for table in metadata.get("tables", []):
        columns = {column["name"].casefold(): column["name"] for column in table.get("columns", [])}
        dimension = columns.get(group) or columns.get(group.removesuffix("s"))
        if dimension is None:
            continue
        metric_name = _metric_column(metric, columns)
        aggregation = "sum"
        if metric_name is None:
            for prefix, operation in AGGREGATIONS.items():
                if metric.startswith(prefix) and (metric_name := _metric_column(metric[len(prefix):], columns)):
                    aggregation = operation
                    break
        if metric_name is None:
            continue
        if display:
            unit = FIELD_WITH_UNIT.fullmatch(metric_name.casefold())
            display_field = display["display"]
            if _metric_column(display_field, columns) != metric_name and (not unit or display_field != unit["field"]):
                continue
        plans.append(AnalysisPlan(
            operation="top_n" if match["direction"].lower() in {"top", "highest"} else "bottom_n",
            table=table["name"],
            dimension_column=dimension,
            column=metric_name,
            limit=limit,
            rank_aggregation=aggregation,
        ))
    return plans[0] if len(plans) == 1 else None
