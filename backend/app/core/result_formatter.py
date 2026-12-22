from __future__ import annotations

from collections import Counter
from typing import Any


def extract_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return payload["results"][0]["tables"][0].get("rows", [])
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("Power BI returned an unexpected query result.") from error


def format_result_table(rows: list[dict[str, Any]]) -> str:
    """Keep the exact values and order returned by Power BI in the chat table."""
    keys = list(dict.fromkeys(key for row in rows for key in row))
    labels = [key.rsplit("[", 1)[-1].removesuffix("]") if key.endswith("]") else key for key in keys]
    counts = Counter(labels)
    headings = [label if counts[label] == 1 else key for key, label in zip(keys, labels, strict=True)]
    lines = [" | ".join(headings)]
    for row in rows:
        lines.append(" | ".join(str(row[key]) if row.get(key) is not None else "(blank)" for key in keys))
    return "\n".join(lines)
