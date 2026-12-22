from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    model_id: str = Field(default="sales", min_length=1, max_length=100)
    session_id: str = Field(min_length=1, max_length=200)
    # Older visual packages may still send this field. Report filters come from the question.
    filters: dict[str, list[str]] = Field(default_factory=dict, exclude=True)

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
    mode: Literal["live"] = "live"
    request_id: str
    error: ErrorDetail | None = None
    dax: str | None = None


class QueryDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    disposition: Literal["query", "list_columns", "introduction", "clarify", "out_of_scope", "needs_model"]
    metadata_table: str | None = Field(default=None, min_length=1)
    clarification: str | None = Field(default=None, max_length=300)
    reply: str | None = Field(default=None, max_length=450)
    introduced_name: str | None = Field(default=None, max_length=100)
    dax: str | None = Field(default=None, min_length=1, max_length=12000)

    @field_validator("reply", "introduced_name")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        return (value.strip() or None) if value is not None else None

    @model_validator(mode="after")
    def validate_disposition(self) -> QueryDecision:
        if (self.disposition == "list_columns") != (self.metadata_table is not None):
            raise ValueError("A column listing requires a table name, and only a column listing can name a metadata table.")
        if self.clarification is not None and self.disposition != "clarify":
            raise ValueError("Only clarification responses may include clarification text.")
        if (self.disposition == "introduction") != (self.reply is not None):
            raise ValueError("Only introductory responses may include a conversational reply, and every introduction requires one.")
        if self.introduced_name is not None and self.disposition != "introduction":
            raise ValueError("A name can be saved only from an introductory message.")
        if (self.disposition == "query") != (self.dax is not None):
            raise ValueError("Only query decisions may contain DAX, and every query requires it.")
        return self


class FormattedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    answer: str = Field(min_length=1, max_length=1500)
