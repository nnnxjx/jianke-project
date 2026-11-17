from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any


def parse_date(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def build_export_date_ranges(
    start: date | str,
    end: date | str | None = None,
    *,
    today: date | None = None,
    max_days: int = 31,
) -> list[tuple[date, date]]:
    today = today or date.today()
    start_date = parse_date(start)
    end_date = parse_date(end) if end else today
    end_date = min(end_date, today)

    if max_days <= 0:
        raise ValueError("max_days must be greater than 0")
    if start_date > end_date:
        return []

    ranges: list[tuple[date, date]] = []
    current = start_date
    while current <= end_date:
        current_end = min(current + timedelta(days=max_days - 1), end_date)
        ranges.append((current, current_end))
        current = current_end + timedelta(days=1)
    return ranges


def date_start_millis(value: date) -> int:
    return int(datetime.combine(value, datetime.min.time()).timestamp() * 1000)


def date_end_millis(value: date) -> int:
    end_of_day = datetime.combine(value, datetime.max.time())
    return int(end_of_day.timestamp() * 1000)


def format_pdd_timestamp(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, str):
        if len(value) >= 10 and value[4:5] == "-" and value[7:8] == "-":
            return value[:10]
        try:
            value = float(value)
        except ValueError:
            return ""
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 9_999_999_999:
            seconds = seconds / 1000
        return datetime.fromtimestamp(seconds).strftime("%Y-%m-%d")
    return ""


def find_report_for_range(
    reports: list[dict[str, Any]],
    start: date,
    end: date,
) -> dict[str, Any] | None:
    start_text = start.strftime("%Y-%m-%d")
    end_text = end.strftime("%Y-%m-%d")

    for report in reports:
        if (
            format_pdd_timestamp(report.get("queryBeginTime")) == start_text
            and format_pdd_timestamp(report.get("queryEndTime")) == end_text
        ):
            return report
    return None


def unwrap_pdd_response(response: Any) -> Any:
    if not isinstance(response, dict):
        return response

    if response.get("success") is False:
        raise ValueError(
            response.get("error_msg")
            or response.get("errorMsg")
            or response.get("message")
            or "PDD API request failed"
        )

    code = response.get("code")
    if code not in (None, 0, "0", 200, "200"):
        raise ValueError(
            response.get("error_msg")
            or response.get("errorMsg")
            or response.get("message")
            or f"PDD API request failed with code {code}"
        )

    for key in ("result", "data"):
        if key in response:
            return response[key]
    return response
