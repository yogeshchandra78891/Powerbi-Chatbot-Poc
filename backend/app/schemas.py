from __future__ import annotations

from datetime import date
import re
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    model_id: str = Field(default="sales", min_length=1, max_length=100)
    session_id: str = Field(min_length=1, max_length=200)
    filters: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("question")
    @classmethod
    def question_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question cannot be blank")
        return value


class ErrorDetail(BaseModel):
    code: str
    message: str


class ChatResponse(BaseModel):
    success: bool
    answer: str | None = None
    data: list[dict[str, Any]] = Field(default_factory=list)
    applied_filters: dict[str, list[str]] = Field(default_factory=dict)
    mode: Literal["mock", "live"]
    request_id: str
    error: ErrorDetail | None = None
    dax: str | None = None


FilterOperator = Literal[
    "eq", "not_eq", "in", "not_in", "contains", "not_contains", "starts_with", "ends_with",
    "gt", "gte", "lt", "lte", "between",
]


class QuestionFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    operator: FilterOperator = "eq"
    values: list[str] = Field(min_length=1, max_length=50)


TimeGrain = Literal["day", "week", "month", "quarter", "year"]
Aggregation = Literal["sum", "average", "minimum", "maximum", "count", "distinct_count"]
MetricOperation = Literal["sum", "average", "minimum", "maximum", "count", "distinct_count", "measure"]
DatePeriod = Literal[
    "today", "yesterday", "this_week", "last_week", "this_month", "last_month",
    "first_day_this_month", "this_quarter", "last_quarter", "this_year", "last_year",
    "last_n_days", "last_n_months",
]


class DateFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str | None = None
    period: DatePeriod | None = None
    n: int | None = Field(default=None, ge=1, le=366, strict=True)
    start: date | None = None
    end: date | None = None

    @field_validator("start", "end", mode="before")
    @classmethod
    def require_iso_date(cls, value: Any) -> Any:
        if value is not None and type(value) is not date:
            if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError("Date bounds must use YYYY-MM-DD.")
        return value

    @model_validator(mode="after")
    def validate_range(self) -> DateFilter:
        if self.period is None:
            if self.start is None or self.end is None or self.start > self.end:
                raise ValueError("Provide an ISO start and end date in ascending order.")
        elif self.start is not None or self.end is not None:
            raise ValueError("Use a relative period or explicit date bounds.")
        if (self.n is not None) != (self.period in {"last_n_days", "last_n_months"}):
            raise ValueError("Only last_n_days and last_n_months require n.")
        return self


class MetricSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: MetricOperation
    column: str | None = None
    measure_name: str | None = None


class AnalysisPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal[
        "count", "sum", "average", "minimum", "maximum", "distinct_count",
        "group_by", "top_n", "bottom_n", "measure", "list_records", "distinct_values",
        "compare", "share", "ratio",
    ]
    table: str
    column: str | None = None
    dimension_column: str | None = None
    dimension_columns: list[str] = Field(default_factory=list, max_length=3)
    aggregation: Aggregation | None = None
    measure_name: str | None = None
    select_columns: list[str] = Field(default_factory=list, max_length=5)
    limit: int | None = None
    sort_direction: Literal["asc", "desc"] = "desc"
    rank_aggregation: Literal["sum", "average", "minimum", "maximum"] = "sum"
    filters: list[QuestionFilter] = Field(default_factory=list, max_length=10)
    date_filter: DateFilter | None = None
    date_column: str | None = None
    time_grain: TimeGrain | None = None
    metric: MetricSpec | None = None
    denominator: MetricSpec | None = None
    comparison_key: str | None = None
    comparison_values: list[str] = Field(default_factory=list, max_length=10)
    comparison_periods: list[DateFilter] = Field(default_factory=list, max_length=2)

    @property
    def dimensions(self) -> list[str]:
        return self.dimension_columns or ([self.dimension_column] if self.dimension_column is not None else [])

    @property
    def group_aggregation(self) -> Aggregation:
        return self.aggregation or (self.rank_aggregation if self.operation in {"top_n", "bottom_n"} else "sum")


class PlanningResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disposition: Literal["query", "greeting", "clarify"]
    analysis: AnalysisPlan | None = None
    clarification: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def validate_disposition(self) -> PlanningResult:
        if (self.disposition == "query") != (self.analysis is not None):
            raise ValueError("Only query plans may contain an analysis, and every query requires one.")
        if self.clarification is not None and self.disposition != "clarify":
            raise ValueError("Only clarification responses may include clarification text.")
        return self
