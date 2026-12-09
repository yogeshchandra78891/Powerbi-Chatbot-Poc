from datetime import date

import pytest
from pydantic import ValidationError

from app.core.date_resolver import resolve_date_column, resolve_date_range
from app.schemas import DateFilter


@pytest.mark.parametrize("period,n,start,end", [
    ("today", None, date(2024, 3, 1), date(2024, 3, 2)),
    ("yesterday", None, date(2024, 2, 29), date(2024, 3, 1)),
    ("this_week", None, date(2024, 2, 26), date(2024, 3, 4)),
    ("last_week", None, date(2024, 2, 19), date(2024, 2, 26)),
    ("this_month", None, date(2024, 3, 1), date(2024, 4, 1)),
    ("last_month", None, date(2024, 2, 1), date(2024, 3, 1)),
    ("first_day_this_month", None, date(2024, 3, 1), date(2024, 3, 2)),
    ("this_quarter", None, date(2024, 1, 1), date(2024, 4, 1)),
    ("last_quarter", None, date(2023, 10, 1), date(2024, 1, 1)),
    ("this_year", None, date(2024, 1, 1), date(2025, 1, 1)),
    ("last_year", None, date(2023, 1, 1), date(2024, 1, 1)),
    ("last_n_days", 2, date(2024, 2, 29), date(2024, 3, 2)),
    ("last_n_months", 3, date(2023, 12, 1), date(2024, 3, 1)),
])
def test_relative_periods_use_calendar_boundaries(period, n, start, end):
    window = resolve_date_range(DateFilter(column="Order Date", period=period, n=n), date(2024, 3, 1))
    assert (window.start, window.end) == (start, end)


def test_explicit_date_includes_end_of_year_and_has_an_exclusive_end():
    spec = DateFilter(column="Order Date", start="2024-12-31", end="2024-12-31")
    window = resolve_date_range(spec, date(2026, 1, 1))
    assert (window.start, window.end) == (date(2024, 12, 31), date(2025, 1, 1))
    assert window.description() == "31 Dec 2024"


@pytest.mark.parametrize("values", [
    {}, {"start": "2024-02-29"}, {"start": "2025-02-29", "end": "2025-03-01"},
    {"start": "2024-04-01", "end": "2024-03-01"},
    {"period": "last_n_days", "n": 367}, {"period": "last_n_days"},
    {"period": "last_month", "n": 1}, {"period": "last_month", "start": "2024-01-01", "end": "2024-01-01"},
    {"start": 1709251200, "end": "2024-03-01"},
])
def test_invalid_dates_must_be_clarified(values):
    with pytest.raises(ValidationError):
        DateFilter(**values)


def test_date_column_inference_prefers_order_date_then_asks_for_clarification():
    dates = {"Ordered": "date", "Shipped": "datetime", "Order_Date": "date", "Units": "int64"}
    assert resolve_date_column(None, dates) == "Order_Date"
    assert resolve_date_column("Shipped", dates) == "Shipped"
    with pytest.raises(ValueError, match="Which date column"):
        resolve_date_column(None, {"Ordered": "date", "Shipped": "date"})
    with pytest.raises(ValueError, match="require a Date or Date/Time"):
        resolve_date_column("Units", dates)
    with pytest.raises(ValueError, match='published Power BI column "Order Date" is text'):
        resolve_date_column("Order Date", {"Order Date": "text"})
