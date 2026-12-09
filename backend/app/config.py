from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import os

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr, field_validator

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")


def _local_visual_key(settings: dict) -> str | None:
    explicit_key = os.getenv("LOCAL_VISUAL_TOKEN")
    if explicit_key:
        return explicit_key
    if settings["app_env"] == "development" and settings["app_mode"] == "live":
        try:
            return (BACKEND_DIR / ".local-visual-key").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            pass
    return None


class Settings(BaseModel):
    app_env: str = Field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    app_mode: str = Field(default_factory=lambda: os.getenv("APP_MODE", "mock"))
    app_timezone: str = Field(default_factory=lambda: os.getenv("APP_TIMEZONE", "Asia/Kolkata"))
    cors_origins: list[str] = Field(default_factory=lambda: [value.strip() for value in os.getenv("CORS_ORIGINS", "http://localhost:8080,https://localhost:8080").split(",") if value.strip()])
    local_visual_token: SecretStr | None = Field(
        default_factory=_local_visual_key,
        min_length=32,
        validate_default=True,
    )
    gemini_api_key: str | None = Field(default_factory=lambda: os.getenv("GEMINI_API_KEY") or None)
    gemini_model: str | None = Field(default_factory=lambda: os.getenv("GEMINI_MODEL") or None)
    powerbi_tenant_id: str | None = Field(default_factory=lambda: os.getenv("POWERBI_TENANT_ID") or None)
    powerbi_client_id: str | None = Field(default_factory=lambda: os.getenv("POWERBI_CLIENT_ID") or None)
    powerbi_dataset_id: str | None = Field(default_factory=lambda: os.getenv("POWERBI_DATASET_ID") or None)
    powerbi_scope: str = Field(default_factory=lambda: os.getenv("POWERBI_SCOPE", "https://analysis.windows.net/powerbi/api/Dataset.Read.All"))
    model_alias: str = Field(default_factory=lambda: os.getenv("MODEL_ALIAS", "sales"))
    metadata_path: Path = Field(default_factory=lambda: BACKEND_DIR / os.getenv("METADATA_PATH", "./metadata"))
    request_timeout_seconds: int = Field(default_factory=lambda: int(os.getenv("REQUEST_TIMEOUT_SECONDS", "30")))
    max_result_rows: int = Field(default_factory=lambda: int(os.getenv("MAX_RESULT_ROWS", "100")))
    max_top_n: int = Field(default_factory=lambda: int(os.getenv("MAX_TOP_N", "20")))
    record_list_dataset_id: str | None = Field(default_factory=lambda: os.getenv("RECORD_LIST_DATASET_ID") or None)
    record_list_table: str | None = Field(default_factory=lambda: os.getenv("RECORD_LIST_TABLE") or None)
    record_list_columns: list[str] = Field(default_factory=lambda: [
        name.strip() for name in os.getenv("RECORD_LIST_COLUMNS", "").split(",") if name.strip()
    ])
    distinct_values_dataset_id: str | None = Field(default_factory=lambda: os.getenv("DISTINCT_VALUES_DATASET_ID") or None)
    distinct_values_columns: dict[str, list[str]] = Field(
        default_factory=lambda: json.loads(os.getenv("DISTINCT_VALUES_COLUMNS", "{}") or "{}"),
        validate_default=True,
    )
    enable_debug_dax: bool = Field(default_factory=lambda: os.getenv("ENABLE_DEBUG_DAX", "false").lower() == "true")

    @field_validator("app_mode")
    @classmethod
    def valid_mode(cls, value: str) -> str:
        if value not in {"mock", "live"}:
            raise ValueError("APP_MODE must be mock or live")
        return value

    def validate_live_configuration(self) -> None:
        missing = [name for name, value in {
            "GEMINI_API_KEY": self.gemini_api_key, "GEMINI_MODEL": self.gemini_model,
            "POWERBI_TENANT_ID": self.powerbi_tenant_id, "POWERBI_CLIENT_ID": self.powerbi_client_id,
            "POWERBI_DATASET_ID": self.powerbi_dataset_id,
        }.items() if not value]
        if missing:
            raise ValueError("Live mode requires: " + ", ".join(missing))


@lru_cache
def get_settings() -> Settings:
    return Settings()
