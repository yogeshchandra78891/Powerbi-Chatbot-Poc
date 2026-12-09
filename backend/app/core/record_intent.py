from __future__ import annotations

import re

from app.core.filter_mapper import DATE_TYPES, question_filter_mappings
from app.core.query_validator import PlanValidationError
from app.schemas import AnalysisPlan, QuestionFilter


LIST_REQUEST = re.compile(
    r"(?:(?:can|could|would) you )?"
    r"(?:(?:give|show) me(?: (?:a )?list of)?|list(?: down)?|show|return) "
    r"(?:the )?(?P<projection>.+?) "
    r"(?P<connector>where|with|who have|that have|(?:who|that) (?:are|is) from) (?P<conditions>.+)",
    re.IGNORECASE,
)
CLAUSE = re.compile(
    r"(?P<field>.+?)(?:\s*(?<![<>=!])=(?!=)\s*|\s+(?:as|is|equals?)\s+)(?P<value>.+)",
    re.IGNORECASE,
)
SEPARATOR = re.compile(r"""(?P<quoted>"(?:[^"]|"")*"|'(?:[^']|'')*')|,\s*(?:and\s+)?|\s+and\s+""", re.IGNORECASE)
TABLE_REFERENCE = re.compile(r"\s+from\s+(?:the\s+)?(?P<table>.+?)(?:\s+table)?$", re.IGNORECASE)
NAME_PROJECTION = re.compile(r"names? of (?:the )?(?P<entity>.+)")


def _split_items(text: str) -> list[str]:
    parts = []
    start = 0
    for match in SEPARATOR.finditer(text):
        if match.group("quoted") is None:
            parts.append(text[start:match.start()].strip())
            start = match.end()
    parts.append(text[start:].strip())
    return parts


def _label(value: str) -> str:
    return " ".join(value.casefold().split())


def explicit_record_list_plan(question: str, metadata: dict, table: str) -> AnalysisPlan | None:
    request = LIST_REQUEST.fullmatch(question.strip().rstrip(".?!"))
    if request is None:
        return None

    projection = request["projection"]
    source = TABLE_REFERENCE.search(projection)
    if source:
        if _label(source["table"]) != _label(table):
            return None
        projection = projection[:source.start()]
    visible_table = next((item for item in metadata["tables"] if item["name"] == table), None)
    if visible_table is None:
        return None
    columns = {_label(column["name"]): column["name"] for column in visible_table["columns"]}
    selected = []
    for field in _split_items(projection):
        label = re.sub(r"^(?:(?:their|its)\s+)?respective\s+", "", _label(field))
        if label not in columns and (name := NAME_PROJECTION.fullmatch(label)):
            entity = name["entity"]
            label = f"{entity} name"
            if label not in columns:
                label = f"{entity.removesuffix('s')} name"
        if label not in columns:
            return None
        selected.append(columns[label])

    mappings = question_filter_mappings(metadata)
    date_fields = {
        (item["name"], column["name"])
        for item in metadata["tables"] for column in item["columns"]
        if column["data_type"].casefold() in DATE_TYPES
    }
    filters = []
    for text in _split_items(request["conditions"]):
        clause = CLAUSE.fullmatch(text)
        if clause:
            field = _label(clause["field"])
            matches = [
                key for key, mapping in mappings.items()
                if field in {
                    _label(key), _label(mapping["column"]),
                    _label(f'{mapping["table"]}[{mapping["column"]}]'),
                }
            ]
            if len(matches) != 1:
                raise PlanValidationError(f'Could not identify the filter field "{clause["field"].strip()}". Use its exact name from Power BI.')
            key, value = matches[0], clause["value"].strip()
        elif request["connector"].lower().endswith(" from"):
            matches = []
            for key, mapping in mappings.items():
                suffix = r"\s+".join(re.escape(word) for word in mapping["column"].split())
                match = re.fullmatch(rf"(?:the\s+)?(.+?)\s+{suffix}", text, re.IGNORECASE)
                if match:
                    matches.append((key, match[1]))
            if len(matches) != 1:
                return None
            key, value = matches[0]
        else:
            return None
        target = mappings[key]
        if (target["table"], target["column"]) in date_fields:
            return None
        if value[:1] in {"'", '"'} and value[-1:] == value[:1]:
            value = value[1:-1].replace(value[0] * 2, value[0])
        elif re.search(
            r"^(?:not|greater|less|between|at least|at most|starting with|ending with)\b"
            r"|\b(?:or|today|yesterday|(?:this|last)\s+(?:[0-9]+\s+)?(?:days?|weeks?|months?|quarters?|years?))\b|[<>=]",
            value, re.IGNORECASE,
        ):
            return None
        filters.append(QuestionFilter(key=key, values=[value]))

    return AnalysisPlan(operation="list_records", table=table, select_columns=selected, filters=filters)
