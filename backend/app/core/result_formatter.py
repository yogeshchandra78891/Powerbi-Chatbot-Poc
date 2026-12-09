from __future__ import annotations

from typing import Any

from app.schemas import AnalysisPlan


def extract_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return payload["results"][0]["tables"][0].get("rows", [])
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("Power BI returned an unexpected query result.") from error


def format_answer(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No data matched the requested analysis and active filters."
    if len(rows) == 1:
        fields = list(rows[0].items())
        if len(fields) == 1:
            label, value = fields[0]
            return f"{label}: {value}."
    return f"I found {len(rows)} result rows."


def format_record_list(
    rows: list[dict[str, Any]], table: str, columns: list[str], limit: int
) -> tuple[str, list[dict[str, Any]]]:
    if not rows:
        return "No matching records were found.", []
    visible_rows = [
        {column: row.get(f"{table}[{column}]") for column in columns}
        for row in rows[:limit]
    ]
    header = f"Showing {limit} of multiple distinct matches." if len(rows) > limit else f"Distinct matches: {len(visible_rows)}."
    lines = [
        " | ".join(str(row[column]) if row[column] is not None else "—" for column in columns)
        for row in visible_rows
    ]
    return "\n".join([header, " | ".join(columns), *lines]), visible_rows


def format_trend(rows: list[dict[str, Any]], grain: str, limit: int) -> str:
    if not rows:
        return format_answer(rows)
    lines = [f"Trend by {grain}"]
    for row in rows[:limit]:
        period = str(row.get("[Period]", "")).split("T", 1)[0]
        value = row.get("[Total]")
        lines.append(f"{period} | {value if value is not None else '(blank)'}")
    if len(rows) > limit:
        lines.append(f"Showing the first {limit} periods. More periods matched.")
    return "\n".join(lines)


def format_ranked_results(plan: AnalysisPlan, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return format_answer(rows)
    direction = "Top" if plan.operation == "top_n" else "Bottom"
    aggregation = plan.group_aggregation.replace("_", " ").capitalize()
    label = f"{aggregation} of {plan.column}" if plan.column else "Record count"
    dimension = f"{plan.table}[{plan.dimensions[0]}]"
    header = f"{direction} {len(rows)} by {label}"
    lines = []
    for rank, row in enumerate(rows, start=1):
        name, value = row.get(dimension), row.get("[Total]")
        amount = f"{value:,}" if isinstance(value, (int, float)) else str(value)
        lines.append(f"{rank}. {name if name is not None else '(blank)'} | {amount}")
    return "\n".join([header, *lines])


def format_grouped_results(plan: AnalysisPlan, rows: list[dict[str, Any]], limit: int) -> str:
    visible = rows[:limit]
    if plan.operation in {"top_n", "bottom_n"}:
        answer = format_ranked_results(plan, visible)
    elif rows:
        dimensions = [f"{plan.table}[{name}]" for name in plan.dimensions]
        lines = [" | ".join([*plan.dimensions, "Total"])]
        for row in visible:
            values = [row.get(name) for name in [*dimensions, "[Total]"]]
            lines.append(" | ".join(str(value) if value is not None else "(blank)" for value in values))
        answer = "\n".join(lines)
    else:
        answer = format_answer(rows)
    if len(rows) > limit:
        answer += f"\nShowing {limit} groups. More groups matched."
    return answer


def _number(value: Any, *, percent: bool = False) -> str:
    if value is None:
        return "—"
    if percent:
        return f"{value:,.2f}%"
    return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}"


def format_calculation(operation: str, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return format_answer(rows)
    if operation == "compare":
        lines = ["Comparison | Value | Difference from first | % difference"]
        for row in rows:
            cells = [
                str(row.get("[Comparison]", "")), _number(row.get("[Value]")),
                _number(row.get("[Difference]")), _number(row.get("[Percent Difference]"), percent=True),
            ]
            lines.append(" | ".join(cells))
        return "\n".join(lines)
    key = "[Percentage]" if operation == "share" else "[Ratio]"
    value = rows[0].get(key)
    if value is None:
        return "The result is undefined because the denominator is zero or the calculation has no matching data."
    label = "Share" if operation == "share" else "Ratio"
    return f"{label}: {_number(value, percent=operation == 'share')}."
