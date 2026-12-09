from __future__ import annotations

import re

from app.schemas import AnalysisPlan

RANK_REQUEST = re.compile(
    r"(?:(?:can|could|would) you )?(?:(?:give|show|list)(?: me)? )?(?:the )?"
    r"(?P<direction>top|bottom) (?P<limit>[0-9]{1,4}) (?P<group>.+?) by (?P<metric>.+)",
    re.IGNORECASE,
)
AGGREGATIONS = {
    "sum of ": "sum", "total ": "sum", "average ": "average", "avg ": "average",
    "highest ": "maximum", "maximum ": "maximum", "lowest ": "minimum", "minimum ": "minimum",
}


def explicit_rank_plan(question: str, metadata: dict) -> AnalysisPlan | None:
    match = RANK_REQUEST.fullmatch(question.strip().rstrip(".?!"))
    if match is None:
        return None
    group = match["group"].strip().casefold()
    metric = match["metric"].strip().casefold()
    plans = []
    for table in metadata.get("tables", []):
        columns = {column["name"].casefold(): column["name"] for column in table.get("columns", [])}
        dimension = columns.get(group) or columns.get(group.removesuffix("s"))
        if dimension is None:
            continue
        metric_name = columns.get(metric)
        aggregation = "sum"
        if metric_name is None:
            for prefix, operation in AGGREGATIONS.items():
                if metric.startswith(prefix) and metric[len(prefix):] in columns:
                    metric_name = columns[metric[len(prefix):]]
                    aggregation = operation
                    break
        if metric_name is not None:
            plans.append(AnalysisPlan(
                operation="top_n" if match["direction"].lower() == "top" else "bottom_n",
                table=table["name"],
                dimension_column=dimension,
                column=metric_name,
                limit=int(match["limit"]),
                rank_aggregation=aggregation,
            ))
    return plans[0] if len(plans) == 1 else None
