from __future__ import annotations

from io import BytesIO
import re

import pyarrow
import requests


_DAX_LEXEMES = re.compile(
    r"""(?P<ignored>\s+|//[^\r\n]*|--[^\r\n]*|/\*[\s\S]*?\*/)|"""
    r"""(?P<quoted>"(?:[^"]|"")*"|'(?:[^']|'')*'|\[(?:[^\]]|\]\])*\])|"""
    r"""(?P<word>[a-zA-Z_][a-zA-Z_0-9]*)|(?P<other>.)"""
)
_WRITE_KEYWORDS = {"ALTER", "CREATE", "DELETE", "DROP", "INSERT", "MERGE", "TRUNCATE", "UPDATE", "UPSERT"}


def require_read_only_dax(query: str) -> str:
    """Accept one result-producing DAX query for the read-only Execute Queries endpoint."""
    tokens = [
        (match.lastgroup, match[0].upper()) for match in _DAX_LEXEMES.finditer(query)
        if match.lastgroup != "ignored"
    ]
    keywords = [value for kind, value in tokens if kind == "word"]
    if (
        not tokens
        or tokens[0] not in {("word", "EVALUATE"), ("word", "DEFINE")}
        or keywords.count("EVALUATE") != 1
        or keywords.count("DEFINE") != int(tokens[0] == ("word", "DEFINE"))
        or _WRITE_KEYWORDS.intersection(keywords)
        or any(kind == "other" and value in {';', '"', "'", "[", "]", "`"} for kind, value in tokens)
    ):
        raise ValueError("Gemini must return a single read-only DAX query with one EVALUATE statement.")
    return query.strip()


MODEL_SCHEMA_QUERY = """
EVALUATE SELECTCOLUMNS(
    FILTER(INFO.VIEW.TABLES(), NOT [IsHidden]),
    "Name", [Name]
)
EVALUATE SELECTCOLUMNS(
    FILTER(INFO.VIEW.COLUMNS(), NOT [IsHidden]),
    "Table", [Table], "Name", [Name], "DataType", [DataType]
)
EVALUATE SELECTCOLUMNS(
    FILTER(INFO.VIEW.MEASURES(), NOT [IsHidden]),
    "Table", [Table], "Name", [Name]
)
EVALUATE SELECTCOLUMNS(
    INFO.VIEW.RELATIONSHIPS(),
    "FromTable", [FromTable], "FromColumn", [FromColumn],
    "ToTable", [ToTable], "ToColumn", [ToColumn],
    "IsActive", [IsActive], "CrossFilteringBehavior", [CrossFilteringBehavior]
)
"""


class PowerBIService:
    def __init__(self, dataset_id: str, timeout_seconds: int):
        self.dataset_id = dataset_id
        self.timeout_seconds = timeout_seconds

    def read_model_schema(self, access_token: str) -> list[list[dict]]:
        url = f"https://api.powerbi.com/v1.0/myorg/datasets/{self.dataset_id}/executeDaxQueries"
        try:
            response = requests.post(
                url,
                headers={"Authorization": f"Bearer {access_token}"},
                json={"query": MODEL_SCHEMA_QUERY},
                timeout=self.timeout_seconds,
            )
        except requests.RequestException as error:
            raise ConnectionError("Could not reach Power BI to read the semantic model schema.") from error
        if response.status_code in {401, 403}:
            raise PermissionError("Power BI denied access to the semantic model schema.")
        if not response.ok:
            raise ValueError(f"Power BI could not return the semantic model schema (HTTP {response.status_code}).")

        results = []
        stream = BytesIO(response.content)
        try:
            while stream.tell() < len(response.content):
                with pyarrow.ipc.open_stream(stream) as reader:
                    metadata = reader.schema.metadata or {}
                    if metadata.get(b"IsError", b"").lower() == b"true":
                        raise ValueError("Power BI rejected the semantic model metadata query. Verify that metadata queries and XMLA are available for this model.")
                    results.append([
                        {name.strip("[]"): value for name, value in row.items()}
                        for row in reader.read_all().to_pylist()
                    ])
        except (pyarrow.ArrowInvalid, OSError) as error:
            raise ValueError("Power BI returned an unreadable semantic model schema.") from error
        if len(results) != 4:
            raise ValueError("Power BI returned an incomplete semantic model schema.")
        return results

    def execute_dax(self, access_token: str, dax: str) -> dict:
        url = f"https://api.powerbi.com/v1.0/myorg/datasets/{self.dataset_id}/executeQueries"
        try:
            response = requests.post(url, headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}, json={"queries": [{"query": dax}], "serializerSettings": {"includeNulls": True}}, timeout=self.timeout_seconds)
        except requests.RequestException as error:
            raise ConnectionError("Could not reach the Power BI service.") from error
        if response.status_code in {401, 403}:
            raise PermissionError("Power BI authentication or dataset permission was denied.")
        if response.status_code == 404:
            raise ValueError("The configured Power BI dataset was not found.")
        if response.status_code == 429:
            raise RuntimeError("Power BI is throttling requests. Please try again shortly.")
        if response.status_code == 400:
            raise ValueError("Power BI rejected the generated DAX query.")
        if not response.ok:
            raise RuntimeError("Power BI could not execute the analytical query.")
        payload = response.json()
        if payload.get("results", [{}])[0].get("error"):
            raise ValueError("Power BI rejected the generated analytical query.")
        return payload
