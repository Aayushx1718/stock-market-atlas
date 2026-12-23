"""Published cash-equity schedules and local date-specific overrides."""
import json
import os
from calendar import monthrange
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException

try:
    IST = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Windows without tzdata. Modern exchange schedules are fixed at UTC+05:30.
    from datetime import timezone
    IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")

router = APIRouter(prefix="/api")
REGULAR = ("09:00", "09:15", "15:30")


def month_before(day):
    year, month = (day.year, day.month - 1) if day.month > 1 else (day.year - 1, 12)
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def schedule_days(start, end):
    return (start + timedelta(days=offset) for offset in range((end - start).days + 1))


def read_calendar(exchange, year):
    filename = f"{exchange}-{year}.json"
    local = Path(os.environ.get("ATLAS_DATA_DIR", "data")) / "calendars" / filename
    path = local if local.is_file() else Path(__file__).with_name("calendars") / filename
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("source", "").startswith("https://"):
        raise ValueError("Calendar requires an official source URL")
    for dates in ("holidays", "overrides"):
        if not isinstance(data.get(dates), dict) or any(date.fromisoformat(day).year != year for day in data[dates]):
            raise ValueError(f"Invalid {dates} in {filename}")
    return data


def scheduled_session(day, calendar):
    """Return a tuple of session times, an empty tuple when closed, or None if unknown."""
    if calendar is None:
        return None
    key = day.isoformat()
    overrides = calendar["overrides"]
    if key in overrides:
        value = overrides[key]
        if value is None:
            return None
        if value == []:
            return ()
        if not isinstance(value, list) or len(value) != 3:
            raise ValueError("Override must contain pre-open, open and close")
        parsed = tuple(time.fromisoformat(part) for part in value)
        if any(part.tzinfo for part in parsed) or not parsed[0] <= parsed[1] < parsed[2]:
            raise ValueError("Invalid special-session hours")
        return parsed
    if day.weekday() >= 5 or key in calendar["holidays"]:
        return ()
    return tuple(time.fromisoformat(part) for part in REGULAR)


def market_status(exchange, instant):
    now = instant.astimezone(IST)
    day = now.date()
    cal = read_calendar(exchange, day.year)
    session = scheduled_session(day, cal)
    result = {"exchange": exchange, "status": "Unknown", "next": None, "next_event": None,
              "source": cal["source"] if cal else None, "as_of": now.isoformat(), "basis": "Scheduled"}
    if session is None:
        return result
    if session:
        pre, opening, close = (datetime.combine(day, part, tzinfo=IST) for part in session)
        if now < close:
            status = "Closed" if now < pre else "Pre-open" if now < opening else "Open"
            event, next_at = ("Closes", close) if status == "Open" else ("Opens", opening)
            return {**result, "status": status, "next": next_at.isoformat(), "next_event": event}
    result["status"] = "Closed"
    for next_day in schedule_days(day + timedelta(days=1), day + timedelta(days=31)):
        if next_day.year != day.year:
            cal = read_calendar(exchange, next_day.year)
            day = next_day
        upcoming = scheduled_session(next_day, cal)
        if upcoming is None:
            break
        if upcoming:
            result.update(next=datetime.combine(next_day, upcoming[1], tzinfo=IST).isoformat(), next_event="Opens")
            break
    return result


@router.get("/market-status")
def status(exchange: Literal["NSE", "BSE"] = "NSE", at: datetime | None = None):
    now = at or datetime.now(IST)
    if now.utcoffset() is None:
        raise HTTPException(422, "Specify a UTC offset")
    try:
        return market_status(exchange, now)
    except (OSError, TypeError, ValueError) as error:
        raise HTTPException(422, f"Invalid {exchange} calendar: {error}") from error
