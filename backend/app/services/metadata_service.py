from __future__ import annotations

from functools import lru_cache
from threading import Lock
from time import monotonic

from app.services.powerbi_service import PowerBIService

SCHEMA_CACHE_SECONDS = 300


class MetadataService:
    def __init__(self):
        self._published_models: dict[tuple[str, str], tuple[float, dict]] = {}
        self._refresh_lock = Lock()

    def get_cached_model(self, model_id: str, dataset_id: str) -> dict | None:
        # A chat reply can check the cache while another request is waiting on Power BI.
        cached = self._published_models.get((model_id, dataset_id))
        if cached and monotonic() < cached[0]:
            return cached[1]
        return None

    def get_published_model(self, model_id: str, powerbi: PowerBIService, access_token: str) -> dict:
        with self._refresh_lock:
            cached = self.get_cached_model(model_id, powerbi.dataset_id)
            if cached is not None:
                return cached
            metadata = normalize_published_schema(model_id, powerbi.read_model_schema(access_token))
            self._published_models[(model_id, powerbi.dataset_id)] = (monotonic() + SCHEMA_CACHE_SECONDS, metadata)
            return metadata


@lru_cache(maxsize=1)
def get_metadata_service() -> MetadataService:
    return MetadataService()


def normalize_published_schema(model_id: str, schema: list[list[dict]]) -> dict:
    table_rows, column_rows, measure_rows, relationship_rows = schema
    tables = {row["Name"]: {"name": row["Name"], "columns": [], "measures": []} for row in table_rows}
    if not tables:
        raise ValueError("The published semantic model has no visible tables.")

    for row in column_rows:
        table, name, kind = row["Table"], row["Name"], row["DataType"].casefold()
        if table not in tables:
            continue
        tables[table]["columns"].append({"name": name, "data_type": kind})

    for row in measure_rows:
        if row["Table"] in tables:
            tables[row["Table"]]["measures"].append({"name": row["Name"]})

    return {
        "model_id": model_id,
        "tables": list(tables.values()),
        # A relationship can carry filters through a hidden bridge table.
        "relationships": relationship_rows,
    }
