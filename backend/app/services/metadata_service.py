from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from threading import Lock
from time import monotonic

from app.services.powerbi_service import PowerBIService

SCHEMA_CACHE_SECONDS = 300


class MetadataService:
    def __init__(self, metadata_path: Path):
        self.metadata_path = metadata_path
        self._published_models: dict[tuple[str, str], tuple[float, dict]] = {}
        self._schema_lock = Lock()

    @lru_cache(maxsize=16)
    def get_model(self, model_id: str) -> dict:
        path = self.metadata_path / f"{model_id}.json"
        if not path.is_file():
            raise ValueError("Unknown semantic model alias.")
        with path.open(encoding="utf-8") as file:
            metadata = json.load(file)
        if metadata.get("model_id") != model_id:
            raise ValueError("Semantic model metadata is inconsistent.")
        return metadata

    def get_published_model(self, model_id: str, powerbi: PowerBIService, access_token: str) -> dict:
        key = (model_id, powerbi.dataset_id)
        with self._schema_lock:
            cached = self._published_models.get(key)
            if cached and monotonic() < cached[0]:
                return cached[1]
            metadata = normalize_published_schema(model_id, powerbi.read_model_schema(access_token))
            self._published_models[key] = (monotonic() + SCHEMA_CACHE_SECONDS, metadata)
            return metadata


@lru_cache(maxsize=8)
def get_metadata_service(metadata_path: Path) -> MetadataService:
    return MetadataService(metadata_path)


def normalize_published_schema(model_id: str, schema: list[list[dict]]) -> dict:
    table_rows, column_rows, measure_rows, relationship_rows = schema
    tables = {row["Name"]: {"name": row["Name"], "columns": [], "measures": []} for row in table_rows}
    if not tables:
        raise ValueError("The published semantic model has no visible tables.")

    candidates = []
    for row in column_rows:
        table, name, kind = row["Table"], row["Name"], row["DataType"].casefold()
        if table not in tables:
            continue
        tables[table]["columns"].append({"name": name, "data_type": kind})
        if kind in {"string", "text"}:
            key = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")
            if key:
                candidates.append((key, {"table": table, "column": name}))

    for row in measure_rows:
        if row["Table"] in tables:
            tables[row["Table"]]["measures"].append({"name": row["Name"]})

    counts = Counter(key for key, _ in candidates)
    resolved = []
    for key, mapping in candidates:
        if counts[key] > 1:
            prefix = re.sub(r"[^a-z0-9]+", "_", mapping["table"].casefold()).strip("_")
            if not prefix:
                continue
            key = f"{prefix}__{key}"
        resolved.append((key, mapping))
    unique = Counter(key for key, _ in resolved)
    report_mappings = {key: mapping for key, mapping in resolved if unique[key] == 1}
    question_mappings = report_mappings.copy()
    aliased = {(mapping["table"], mapping["column"]) for mapping in report_mappings.values()}
    for table in tables.values():
        for column in table["columns"]:
            name, field = table["name"], column["name"]
            if (name, field) in aliased:
                continue
            # Keep existing slicer aliases stable and qualify other fields unambiguously.
            escaped_table = name.replace("'", "''")
            key = f"'{escaped_table}'[{field.replace(']', ']]')}]"
            question_mappings[key] = {"table": name, "column": field}
    return {
        "model_id": model_id,
        "tables": list(tables.values()),
        # A relationship can carry filters through a hidden bridge table.
        "relationships": relationship_rows,
        "filter_mappings": report_mappings,
        "question_filter_mappings": question_mappings,
    }
