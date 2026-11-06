from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from croniter import croniter


BUSINESS_TIMEZONE = ZoneInfo("Asia/Shanghai")


def next_cron_fire_utc(expression: str, after_utc: datetime) -> datetime:
    """Return the next fire time as naive UTC; cron is evaluated in Asia/Shanghai."""
    if not expression or len(expression.split()) != 5 or not croniter.is_valid(expression):
        raise ValueError("CRON_EXPRESSION_INVALID")
    aware_utc = after_utc.replace(tzinfo=timezone.utc) if after_utc.tzinfo is None else after_utc.astimezone(timezone.utc)
    local_after = aware_utc.astimezone(BUSINESS_TIMEZONE)
    next_local = croniter(expression, local_after).get_next(datetime)
    if next_local.tzinfo is None:
        next_local = next_local.replace(tzinfo=BUSINESS_TIMEZONE)
    return next_local.astimezone(timezone.utc).replace(tzinfo=None)
