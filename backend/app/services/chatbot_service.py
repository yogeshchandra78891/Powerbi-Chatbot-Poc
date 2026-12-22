"""Coordinate one Power BI chat request.

The FastAPI route supplies the question and any local conversation context. Gemini
can reply to introductions without a Power BI connection. For a report question, it
uses the published model's tables, columns, measures, and relationships to write DAX.
This service checks the DAX, runs it in Power BI, then sends the displayed result rows
back to Gemini to write the answer. The result table uses the same Power BI rows.
"""

from __future__ import annotations

from datetime import date

from requests import RequestException

from app.config import Settings
from app.core.date_resolver import today_in
from app.core.result_formatter import extract_rows, format_result_table
from app.schemas import ChatRequest, QueryDecision
from app.services.auth_service import AuthService
from app.services.gemini_service import GeminiService
from app.services.metadata_service import get_metadata_service
from app.services.powerbi_service import PowerBIService, require_read_only_dax

CLARIFICATION = "Which report field should I use, and what would you like to find out about it?"
OUT_OF_SCOPE = "I can help with introductions and questions about this Power BI report."


class ChatbotService:
    def __init__(self, settings: Settings, *, today: date | None = None):
        self.settings = settings
        self.today = today
        self.context: dict | None = None
        self.conversation_result: QueryDecision | None = None
        self.metadata = get_metadata_service()

    def respond(self, request: ChatRequest) -> tuple[str, list[dict], str | None]:
        """Return the answer, displayed rows, and executed DAX when there is a query."""
        self.conversation_result = None
        if request.model_id != self.settings.model_alias:
            raise ValueError("The requested semantic model is not configured.")
        self.settings.validate_live_configuration()

        dataset_id = self.settings.powerbi_dataset_id or ""
        metadata = self.metadata.get_cached_model(request.model_id, dataset_id)
        gemini = GeminiService(
            self.settings.gemini_api_key or "",
            self.settings.gemini_model or "",
            self.settings.request_timeout_seconds,
        )
        row_limit = max(0, self.settings.max_result_rows)
        today = self.today or today_in(self.settings.app_timezone)
        # Ask for one extra row so the response can tell the user when it was capped.
        query_options = {"context": self.context or {}, "today": today.isoformat(), "row_limit": row_limit + 1}
        result = gemini.create_query(request.question, metadata, **query_options)

        powerbi = PowerBIService(dataset_id, self.settings.request_timeout_seconds)
        token = None
        if result.disposition == "needs_model":
            token = self._powerbi_token()
            metadata = self.metadata.get_published_model(request.model_id, powerbi, token)
            result = gemini.create_query(request.question, metadata, **query_options)

        if result.disposition != "query":
            return self._text_response(result, metadata or {})

        dax = require_read_only_dax(result.dax or "")
        if token is None:
            token = self._powerbi_token()
        rows = extract_rows(powerbi.execute_dax(token, dax))
        visible_rows = rows[:row_limit]
        more_rows = len(rows) > row_limit
        answer = gemini.format_answer(request.question, visible_rows, more_rows=more_rows)
        if visible_rows and (more_rows or len(visible_rows) > 1 or len(visible_rows[0]) > 1):
            answer += "\n\n" + format_result_table(visible_rows)
        if more_rows:
            answer += f"\nShowing {len(visible_rows)} rows. More rows matched."
        return answer, visible_rows, dax

    def _powerbi_token(self) -> str:
        try:
            auth = AuthService(
                self.settings.powerbi_tenant_id or "",
                self.settings.powerbi_client_id or "",
                self.settings.powerbi_scope,
                self.settings.metadata_path.parent / ".msal_token_cache.bin",
                timeout_seconds=self.settings.request_timeout_seconds,
            )
            return auth.get_access_token()
        except RequestException as error:
            raise ConnectionError("Could not reach Microsoft to check Power BI sign-in.") from error

    def _text_response(self, result: QueryDecision, metadata: dict) -> tuple[str, list[dict], None]:
        if result.disposition in {"introduction", "out_of_scope"}:
            self.conversation_result = result
            return result.reply or OUT_OF_SCOPE, [], None
        if result.disposition == "list_columns":
            table = next((item for item in metadata["tables"] if item["name"] == result.metadata_table), None)
            if table is None:
                raise ValueError("The requested table is not available in the published semantic model.")
            names = [column["name"] for column in table["columns"]]
            answer = "\n".join([f"Visible columns in {table['name']} ({len(names)})", *names])
            return answer, [{"Column": name} for name in names], None
        return result.clarification or CLARIFICATION, [], None
