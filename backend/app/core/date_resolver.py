from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.filter_mapper import DATE_TYPES
from app.schemas import DateFilter


DAY = timedelta(days=1)
DAX_DATE_MIN = date(1900, 3, 1)


@dataclass(frozen=True)
class DateRange:
    column: str
    start: date
    end: date

    def description(self) -> str:
        start = f"{self.start.day} {self.start:%b %Y}"
        last = self.end - DAY
        return start if last == self.start else f"between {start} and {last.day} {last:%b %Y}"


def today_in(timezone: str) -> date:
    try:
        return datetime.now(ZoneInfo(timezone)).date()
    except ZoneInfoNotFoundError as error:
        raise ValueError(f'APP_TIMEZONE "{timezone}" must be a valid IANA time zone.') from error


def resolve_date_column(column: str | None, columns: dict[str, str]) -> str:
    candidates = [name for name, kind in columns.items() if kind in DATE_TYPES]
    if column is not None:
        if column not in candidates:
            if column in columns:
                raise ValueError(
                    f'The published Power BI column "{column}" is {columns[column]}. '
                    "Date ranges and trends require a Date or Date/Time column. "
                    "If you changed the type in Desktop, publish the updated model."
                )
            raise ValueError(f'"{column}" must be a visible date or datetime column on the selected table.')
        return column
    if len(candidates) == 1:
        return candidates[0]
    order_dates = [name for name in candidates if "".join(char for char in name.casefold() if char.isalnum()) == "orderdate"]
    if len(order_dates) == 1:
        return order_dates[0]
    if candidates:
        raise ValueError("Which date column should I use? Available date fields: " + ", ".join(candidates) + ".")
    raise ValueError("The selected table has no visible date or datetime column.")


def _shift_month(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, 1)


def _period_bounds(spec: DateFilter, today: date) -> tuple[date, date]:
    period = spec.period
    if period is None:
        return spec.start, spec.end + DAY
    if period in {"today", "yesterday", "last_n_days"}:
        if period == "yesterday":
            return today - DAY, today
        return today - (spec.n - 1 if period == "last_n_days" else 0) * DAY, today + DAY
    if period in {"this_week", "last_week"}:
        monday = today - today.weekday() * DAY
        start = monday - (7 if period == "last_week" else 0) * DAY
        return start, start + 7 * DAY
    month = today.replace(day=1)
    if period == "first_day_this_month":
        return month, month + DAY
    if period == "last_n_months":
        return _shift_month(month, -spec.n), month
    if period.endswith("quarter"):
        anchor, length = _shift_month(month, -((month.month - 1) % 3)), 3
    elif period.endswith("year"):
        anchor, length = date(today.year, 1, 1), 12
    else:
        anchor, length = month, 1
    start = _shift_month(anchor, -length) if period.startswith("last_") else anchor
    return start, _shift_month(start, length)


def resolve_date_range(spec: DateFilter, today: date) -> DateRange:
    if spec.column is None:
        raise ValueError("A date filter requires a validated date column.")
    try:
        start, end = _period_bounds(spec, today)
    except (OverflowError, ValueError) as error:
        raise ValueError("The date range exceeds Power BI's supported date range.") from error
    if start < DAX_DATE_MIN:
        raise ValueError("Date ranges must start on or after 1900-03-01.")
    return DateRange(spec.column, start, end)
