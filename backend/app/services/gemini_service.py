from __future__ import annotations

import json

from google import genai
from google.genai import types
from httpx2 import TimeoutException
from pydantic import BaseModel, ConfigDict, Field

from app.schemas import DateFilter, PlanningResult, QuestionFilter


class GeminiTimeoutError(RuntimeError):
    pass


class QuestionScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filters: list[QuestionFilter] = Field(default_factory=list, max_length=10)
    date_filter: DateFilter | None = None


def _planner_json_schema(model: type[BaseModel] = PlanningResult) -> dict:
    schema = model.model_json_schema()
    # Nested length limits can exceed Gemini's schema complexity limit.
    # Pydantic still enforces them when the complete response is parsed.
    for model in [schema, *schema.get("$defs", {}).values()]:
        for field in model.get("properties", {}).values():
            for variant in [field, *field.get("anyOf", [])]:
                for constraint in ("minItems", "maxItems", "maxLength", "minimum", "maximum", "format"):
                    variant.pop(constraint, None)
    return schema


def _empty_date_filter(value: object) -> bool:
    date_fields = {"column", "period", "n", "start", "end"}
    return isinstance(value, dict) and value.keys() <= date_fields and all(item is None for item in value.values())


def _parse_plan(text: str) -> PlanningResult:
    payload = json.loads(text)
    analysis = payload.get("analysis") if isinstance(payload, dict) else None
    if isinstance(analysis, dict):
        # Gemini can emit a date object containing only null fields for an unused
        # optional field. Preserve any object that contains an actual condition.
        if _empty_date_filter(analysis.get("date_filter")):
            analysis.pop("date_filter")
        periods = analysis.get("comparison_periods")
        compares_values = bool(analysis.get("comparison_key") and analysis.get("comparison_values"))
        if (analysis.get("operation") != "compare" or compares_values) and isinstance(periods, list) and all(map(_empty_date_filter, periods)):
            analysis.pop("comparison_periods")
    return PlanningResult.model_validate(payload)


class GeminiService:
    def __init__(self, api_key: str, model: str, timeout_seconds: int = 30):
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=timeout_seconds * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        self.model = model

    def create_plan(self, question: str, metadata: dict) -> PlanningResult:
        instructions = """
You plan analytics requests for a Power BI semantic model using the supplied metadata.
Respond with the specified JSON schema. Never write DAX or answer with numbers.
Omit fields unrelated to the selected operation. An unused optional object is null,
and an unused list is empty. Never add placeholder objects to a list.

- For a greeting without an analytics request, return disposition greeting and analysis null.
- For a query, use only a listed table, column, or measure and a supported operation.
- For a record list, identify the requested output fields separately from every condition.
  Put only the output fields in select_columns. Use the record_listing entry keyed by the
  selected table. Check output fields against that entry's columns, and check the filter keys
  against its filter_columns. A filter field need not appear in the list of output columns.
  A record list does not need a count or other aggregation.
- For example, given an approved output Contact Name and filter keys region and channel,
  "list Contact Name where Region is West and Channel is Retail" selects only Contact Name,
  and has filters [{"key":"region","operator":"eq","values":["West"]},
  {"key":"channel","operator":"eq","values":["Retail"]}].
  Combine all conditions joined by AND and retain each condition. Never expand the output
  fields to include a filter field unless the user explicitly requests it.
- For requests asking what different values occur in one column, use distinct_values.
  Put the requested column in column and the table in table. Only list values for pairs
  approved in metadata.distinct_values. Use distinct_count only if asked for the number of values.
  A request for one field from matching records, such as "list products purchased by customers
  with Verma in their names", can use distinct_values on Product with a contains condition on
  Customer Name. Keep the condition even though it refers to a different column.
  For example, if Sales[Sales Representative] is approved, "list sales representatives
  who have Singh in their names" is distinct_values on that column, with a contains
  condition and values ["Singh"] on the key for that column.
- For record listings, use whichever supported filter fields the user asks for. A single condition
  is enough, and multiple conditions are allowed. Never invent a filter. The backend also checks
  active report filters. Copy multiword filter values into a single string.
- Prefer an existing measure when it defines the requested business metric. Use sum and average
  only on numeric columns. If the only possible metric column is text, ask for clarification.
- For group_by give one to three dimension_columns and the aggregation (sum, average, minimum,
  maximum, count, or distinct_count). For "average amount by city and channel", set those two
  dimensions, column Amount, and aggregation average.
- For top_n or bottom_n provide one dimension and a limit. For "top 5 cities by number of orders",
  use dimension_columns ["City"], aggregation count and limit 5. Leave column null for row count.
  Use distinct_count and a verified order ID for "by number of distinct orders". For rankings of
  numeric values use sum for totals, average for averages, maximum for highest individual values,
  or minimum for lowest individual values. Use sum by default.
  For "which product has the highest sales amount and what is its amount", use top_n,
  dimension_columns ["Product"], the numeric sales amount column in column, aggregation sum,
  and limit 1. Ranking results already include the amount. Use the top-level column and
  aggregation for group_by, top_n, and bottom_n. The nested metric and denominator fields
  are for compare, share, and ratio.
  "Filtered by" without a comparison or value is missing a condition, not a ranking metric.
- Include every explicit condition in analysis.filters. Use keys exactly as provided in
  metadata.question_filter_mappings. Use the question's literal values as strings, including
  numbers. Use columns from the selected table or from tables that filter it through active
  model relationships. Conditions combine with AND, including conditions on the same field.
- Separate a named item from the common type words that introduce it. For "customers who
  use the mobile phone Galaxy A55", use the Product key with operator eq and values
  ["Galaxy A55"]. "Mobile phone" describes the named item. Never combine the descriptor
  and the model name into one value. The same applies to generic field words such as
  "product" or "model". Keep any independently requested brand, category, or other constraint.
- For one exact value use eq ("City is Delhi"), or not_eq ("City is not Delhi").
  For several alternatives on one field use in ("City is Delhi or Pune"), or not_in
  ("City is neither Delhi nor Pune"). Do not use separate conditions to express OR.
- Text columns support contains ("Name contains Singh"), not_contains ("Name does not
  contain Singh"), starts_with ("Name starts with K"), and ends_with ("Name ends with Lee").
  Use these for substring, prefix, or suffix requests. Use one literal text value, with
  its original spaces. These tests ignore case.
- Numeric columns support gt ("Quantity over 5"), gte ("Quantity at least 5"), lt
  ("Quantity below 5"), lte ("Quantity at most 5"), and inclusive between ("Quantity
  between 5 and 10"). Provide both bounds in ascending order. Do not calculate a value.
- Exact matching and exclusions also support dates and booleans when explicitly specified,
  for example "Order Date is 2026-12-01" and "Is Active is true". Use literal ISO dates.
- Put date ranges in date_filter, with the named date column when specified. For "orders
  on 1 Dec 2026", set start and end both to "2026-12-01". For "last month" use period
  last_month. For "first day of this month" use first_day_this_month. For "last 30 days"
  use last_n_days and n 30. Use only the supported period values. Leave the date column
  unspecified if it is implicit and let the backend select it. Never compute relative dates.
- For trends use a scalar operation and set time_grain to day, week, month, quarter, or year.
  For "monthly order counts this year", use count, time_grain month, and date_filter with
  period this_year. Use date_column when the grouping date is explicitly named.
- For "Online vs Offline sales", use compare, a metric such as
  {"operation":"sum","column":"Sales Amount"}, comparison_key for Sales Channel, and
  comparison_values ["Online","Offline"]. Use comparison_periods with two date filters
  for "this year vs last year". The first value or period is the baseline. For growth,
  put the earlier period first. Put the groups or periods only in the comparison fields.
- For "what percentage of orders used UPI", the complete response, when the Sales table
  has the payment_method key, is {"disposition":"query","analysis":{"operation":"share",
  "table":"Sales","metric":{"operation":"count"},"filters":[{"key":"payment_method",
  "operator":"eq","values":["UPI"]}]}}. Every share must have a question filter or a
  date_filter identifying the numerator. Ask for clarification when it is missing.
  Active report filters affect both numerator and denominator.
- For "average order value", use ratio with metric {"operation":"sum","column":"Sales Amount"}
  and denominator {"operation":"distinct_count","column":"Order ID"} if these fields exist.
  All filters apply to both metrics. A metric can refer to a verified Power BI measure by
  setting operation measure and measure_name. Put metric fields inside metric or denominator.
- If the question refers to a prior query, use metadata.conversation.previous_plan plus the
  recent messages to return a complete updated plan. For "and for Mumbai?", replace an
  existing City condition or add one and keep the other parts of the plan. For "now the
  bottom 5", keep the dimension, metric, and filters, and change the operation and limit.
  Apply only changes the question requests. For a standalone question start fresh. If the
  reference is unclear or missing, ask which analysis to continue.
- If any requested condition cannot be represented, use disposition clarify with analysis null.
  In clarification, briefly name the unsupported condition or field and ask for a supported
  alternative. Never output DAX, answer the analytics question in this field, or drop a condition.
- Use disposition clarify and analysis null for ambiguous, unsupported, or unrelated requests.
  Use count only when the user asks for a count of records, not as a default.
"""
        payload = {"metadata": metadata, "question": question}
        result = _parse_plan(self._generate(instructions, payload, PlanningResult))
        plan = result.analysis
        if plan is None or plan.operation != "share" or plan.filters or plan.date_filter:
            return result

        # Recover the numerator scope if the full plan omitted it.
        scope_instructions = """
Identify the population described by the percentage question, as structured filters
for the numerator. Use exact keys from question_filter_mappings. For a question about
the percentage of orders that used UPI, return the payment_method key with operator eq
and values ["UPI"] if that field exists. Use date_filter for an explicitly requested period
and keep relative periods symbolic. Carry relevant conditions from the previous plan
when the question is a follow-up. If the question lacks a supported condition, return
an empty filters list and null date_filter. Never calculate an answer or write DAX.
"""
        scope_payload = {
            "question": question,
            "table": plan.table,
            "tables": metadata["tables"],
            "question_filter_mappings": metadata.get("question_filter_mappings", {}),
            "conversation": metadata.get("conversation"),
        }
        raw_scope = json.loads(self._generate(scope_instructions, scope_payload, QuestionScope))
        if isinstance(raw_scope, dict) and _empty_date_filter(raw_scope.get("date_filter")):
            raw_scope.pop("date_filter")
        scope = QuestionScope.model_validate(raw_scope)
        if not scope.filters and scope.date_filter is None:
            return PlanningResult(disposition="clarify", clarification="Which values or dates should the percentage include?")
        return result.model_copy(update={"analysis": plan.model_copy(update={
            "filters": scope.filters, "date_filter": scope.date_filter,
        })})

    def _generate(self, instructions: str, payload: dict, schema: type[BaseModel]) -> str:
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=json.dumps(payload),
                config=types.GenerateContentConfig(
                    system_instruction=instructions.strip(),
                    response_mime_type="application/json",
                    response_json_schema=_planner_json_schema(schema),
                    temperature=0,
                ),
            )
        except (TimeoutError, TimeoutException) as error:
            raise GeminiTimeoutError from error
        if not response.text:
            raise ValueError("Gemini returned no analysis plan.")
        return response.text
