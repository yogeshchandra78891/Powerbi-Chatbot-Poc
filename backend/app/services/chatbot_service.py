from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from datetime import date

from app.config import Settings
from app.core.date_resolver import resolve_date_range, today_in
from app.core.dax_builder import build_dax, build_filter_lookup
from app.core.filter_mapper import (
    INCLUSION_OPERATORS,
    FilterConflictError,
    choose_filter_value,
    merge_question_filters,
    validate_filters,
    validate_question_filters,
)
from app.core.query_validator import CALCULATION_OPERATIONS, GROUP_OPERATIONS, authorize_distinct_values, authorize_record_list, distinct_values_policy, record_list_policy, validate_plan
from app.core.rank_intent import explicit_rank_plan
from app.core.record_intent import explicit_record_list_plan
from app.core.result_formatter import extract_rows, format_answer, format_calculation, format_grouped_results, format_record_list, format_trend
from app.schemas import AnalysisPlan, ChatRequest, QuestionFilter
from app.services.auth_service import AuthService
from app.services.gemini_service import GeminiService
from app.services.metadata_service import get_metadata_service
from app.services.mock_service import MockService
from app.services.powerbi_service import PowerBIService

GREETING = "Hi! Ask me to count records, calculate a total, or list values from this model."
CLARIFICATION = "Which model field should I use, and what result or filter do you want? Try an exact value, text match, or numeric comparison."
EXPLICIT_FILTERED_COUNT = re.compile(
    r"count (?:the )?(?:total )?(?:number of )?(?:rows|records) in (?:the )?"
    r"(?P<table>[a-z][a-z0-9_ ]*) table (?:with|where) "
    r"(?P<column>[a-z_]+(?: [a-z_]+)*)\s*=\s*(?P<value>[a-z0-9_-]+)[.?!]?",
    re.IGNORECASE,
)
EXPLICIT_DISTINCT_VALUES = re.compile(
    r"(?:what are|show|list)\s+(?:the\s+)?(?:distinct|unique|different|various)\s+"
    r"(?P<column>.+?)\s+(?:used in|from|in|for)\s+(?:the\s+)?(?P<table>.+?)(?:\s+table)?[.?!]?",
    re.IGNORECASE,
)


def explicit_count_plan(question: str, metadata: dict) -> AnalysisPlan | None:
    match = EXPLICIT_FILTERED_COUNT.fullmatch(question)
    if match is None:
        return None
    for key, mapping in metadata["filter_mappings"].items():
        if (mapping["table"].casefold(), mapping["column"].casefold()) == (
            match["table"].casefold(), match["column"].replace("_", " ").casefold()
        ):
            return AnalysisPlan(
                operation="count",
                table=mapping["table"],
                filters=[QuestionFilter(key=key, values=[match["value"]])],
            )
    return None


def explicit_distinct_plan(question: str, metadata: dict) -> AnalysisPlan | None:
    match = EXPLICIT_DISTINCT_VALUES.fullmatch(question)
    if match is None:
        return None
    tables = [table for table in metadata["tables"] if table["name"].casefold() == match["table"].casefold()]
    if len(tables) != 1:
        return None
    table = tables[0]
    requested = match["column"].casefold()
    exact = [column["name"] for column in table["columns"] if column["name"].casefold() == requested]
    matches = exact or [
        column["name"] for column in table["columns"] if f'{column["name"].casefold()}s' == requested
    ]
    if len(matches) == 1:
        return AnalysisPlan(operation="distinct_values", table=table["name"], column=matches[0])
    return None


class ChatbotService:
    def __init__(self, settings: Settings, *, today: date | None = None):
        self.settings = settings
        self.today = today
        self.context: dict | None = None
        self.completed_plan: AnalysisPlan | None = None
        self.metadata = get_metadata_service(settings.metadata_path)
        self.mock = MockService()

    def respond(self, request: ChatRequest) -> tuple[str, list[dict], dict[str, list[str]], str | None]:
        self.completed_plan = None
        if request.model_id != self.settings.model_alias:
            raise ValueError("The requested semantic model is not configured.")
        if request.question.casefold().strip(" .!?") in {"hi", "hello", "hey", "good morning", "good afternoon"}:
            return GREETING, [], {}, None
        if self.settings.app_mode == "mock":
            metadata = self.metadata.get_model(request.model_id)
            filters = validate_filters(request.filters, metadata)
            answer, data = self.mock.respond(request, filters)
            return answer, data, filters, None

        self.settings.validate_live_configuration()
        powerbi = PowerBIService(self.settings.powerbi_dataset_id or "", self.settings.request_timeout_seconds)
        cache_path = self.settings.metadata_path.parent / ".msal_token_cache.bin"
        auth = AuthService(
            self.settings.powerbi_tenant_id or "",
            self.settings.powerbi_client_id or "",
            self.settings.powerbi_scope,
            cache_path,
        )
        token = auth.get_access_token()
        metadata = self.metadata.get_published_model(request.model_id, powerbi, token)
        filters = validate_filters(request.filters, metadata)
        listing = record_list_policy(self.settings, metadata)
        distinct_listing = distinct_values_policy(self.settings, metadata)
        plan = explicit_count_plan(request.question, metadata) or explicit_distinct_plan(request.question, metadata)
        if plan is None:
            plan = explicit_rank_plan(request.question, metadata)
        if plan is None and len(listing) == 1:
            plan = explicit_record_list_plan(request.question, metadata, next(iter(listing)))
        if plan is None:
            planner_metadata = {**metadata, "record_listing": listing, "distinct_values": distinct_listing}
            if self.context:
                planner_metadata["conversation"] = self.context
            planner = GeminiService(
                self.settings.gemini_api_key or "",
                self.settings.gemini_model or "",
                self.settings.request_timeout_seconds,
            )
            result = planner.create_plan(request.question, planner_metadata)
            if result.disposition == "greeting":
                return GREETING, [], {}, None
            if result.analysis is None:
                return result.clarification or CLARIFICATION, [], {}, None
            plan = result.analysis
        plan = validate_plan(plan, metadata, self.settings.max_top_n)
        date_range = None
        comparison_periods = []
        if plan.date_filter is not None or plan.comparison_periods:
            today = self.today or today_in(self.settings.app_timezone)
            if plan.date_filter is not None:
                date_range = resolve_date_range(plan.date_filter, today)
            comparison_periods = [resolve_date_range(period, today) for period in plan.comparison_periods]
            if len(set(comparison_periods)) != len(comparison_periods):
                raise ValueError("Choose two different date ranges to compare.")
        comparison = None
        if plan.comparison_key is not None:
            comparison = validate_question_filters(
                [QuestionFilter(key=plan.comparison_key, operator="in", values=plan.comparison_values)],
                metadata, plan.table,
            )[0]
            distinct = {value.casefold() if isinstance(value, str) else value for value in comparison.values}
            if len(distinct) != len(comparison.values):
                raise ValueError("Select different values to compare.")
        requested_filters = validate_question_filters(plan.filters, metadata, plan.table)
        list_limit = None
        if plan.operation == "list_records":
            filter_keys = filters.keys() | {condition.key for condition in requested_filters}
            list_limit = authorize_record_list(plan, filter_keys, listing, has_date_filter=date_range is not None)
        elif plan.operation == "distinct_values":
            list_limit = authorize_distinct_values(plan, distinct_listing, self.settings.max_result_rows)

        exact_text = [
            condition for condition in requested_filters
            if condition.operator in INCLUSION_OPERATORS and isinstance(condition.values[0], str)
        ]
        conditions = [condition for condition in requested_filters if condition not in exact_text]
        if exact_text:
            searches: dict[str, list[str]] = defaultdict(list)
            for condition in exact_text:
                searches[condition.key].extend(str(value) for value in condition.values)
            searches = {key: list(dict.fromkeys(values)) for key, values in searches.items()}
            matches = extract_rows(powerbi.execute_dax(token, build_filter_lookup(metadata, searches)))
            candidates = defaultdict(list)
            for row in matches:
                candidates[row["[FilterKey]"], row["[RequestedValue]"]].append(row)
            try:
                for condition in exact_text:
                    values = [
                        choose_filter_value(str(value), candidates[condition.key, value], condition.column)
                        for value in condition.values
                    ]
                    if plan.operation == "share":
                        conditions.append(replace(condition, values=tuple(dict.fromkeys(values))))
                    else:
                        filters = merge_question_filters(filters, {condition.key: values}, metadata)
            except FilterConflictError as error:
                return str(error), [], {}, None
        row_limit = max(0, self.settings.max_result_rows)
        dax = build_dax(
            plan, filters, metadata, list_limit=list_limit, conditions=conditions,
            date_range=date_range, row_limit=row_limit, comparison=comparison, comparison_periods=comparison_periods,
        )
        payload = powerbi.execute_dax(token, dax)
        rows = extract_rows(payload)
        if list_limit is not None:
            columns = [plan.column] if plan.operation == "distinct_values" else plan.select_columns
            answer, rows = format_record_list(rows, plan.table, columns, list_limit)
        elif plan.time_grain is not None:
            answer = format_trend(rows, plan.time_grain, row_limit)
            rows = rows[:row_limit]
        elif plan.operation in GROUP_OPERATIONS:
            answer = format_grouped_results(plan, rows, row_limit)
            rows = rows[:row_limit]
        elif plan.operation in CALCULATION_OPERATIONS:
            answer = format_calculation(plan.operation, rows)
        else:
            rows = rows[:row_limit]
            answer = format_answer(rows)
        if date_range is not None:
            answer = f"Date range on {date_range.column}: {date_range.description()}.\n{answer}"
        self.completed_plan = plan
        return answer, rows, filters, dax
