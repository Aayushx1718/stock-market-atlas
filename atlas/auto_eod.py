"""Run one independent EOD import check per configured exchange."""
import argparse
from collections import defaultdict
import csv
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
from time import monotonic
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter
import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from atlas.backfill import daily_mapping
from atlas.bse_archive import append_sessions, parse_daily, stage_daily
from atlas.db import Base, IntradayBar, Listing, Quote, engine
from atlas.importer import daily_values, import_file, master_snapshot
from atlas.market_calendar import IST, read_calendar, schedule_days, scheduled_session

router = APIRouter(prefix="/api")
VENUES = ("NSE", "BSE")
INTERVAL = timedelta(minutes=30)
LOOKBACK = 31
RETRIES = 8
PUBLICATION_DELAY = timedelta(minutes=30)
MAX_BYTES = 16_000_000
FINAL = re.compile(r"BhavCopy_(NSE|BSE)_CM_0_0_0_(\d{8})_F_0000\.csv(\.zip)?", re.I)


class ExchangeRun(Base):
    __tablename__ = "automatic_eod_exchanges"
    exchange: Mapped[str] = mapped_column(primary_key=True)
    start: Mapped[str]
    next_at: Mapped[str | None]


class DailyRun(Base):
    __tablename__ = "automatic_eod_sessions"
    exchange: Mapped[str] = mapped_column(primary_key=True)
    day: Mapped[str] = mapped_column(primary_key=True)
    attempts: Mapped[int]
    state: Mapped[str]
    message: Mapped[str]
    next_at: Mapped[str]


class DownloadError(Exception):
    def __init__(self, message, *, wait=None, pending=False, terminal=False):
        super().__init__(message)
        self.wait, self.pending, self.terminal = wait, pending, terminal


def root():
    return Path(os.environ.get("ATLAS_DATA_DIR", "data"))


def config_for(exchange):
    path = root() / "auto-eod.json"
    if not path.is_file():
        return None, "Automatic download source is not configured. Manual import is available."
    try:
        item = json.loads(path.read_text(encoding="utf-8")).get(exchange)
        if item is None:
            return None, "Automatic download source is not configured for this exchange."
        if not isinstance(item, dict):
            raise ValueError()
        if item.get("authorized") is not True:
            return None, "Automated download permission has not been confirmed for this exchange."
        if item.get("start_from"):
            date.fromisoformat(item["start_from"])
        source_url(exchange, date(2026, 12, 7), item)
        return item, None
    except (OSError, KeyError, IndexError, AttributeError, TypeError, ValueError):
        return None, "Invalid data/auto-eod.json. Supply an authorized HTTPS final bhavcopy URL template."


def source_url(exchange, day, config):
    url = config["url_template"].format(yyyymmdd=day.strftime("%Y%m%d"), date=day.isoformat())
    parts = urlsplit(url)
    final_name = Path(parts.path).name
    name = FINAL.fullmatch(final_name)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.fragment or
            not name or name[1].upper() != exchange or name[2] != day.strftime("%Y%m%d") or
            "{yyyymmdd}" not in config["url_template"]):
        raise ValueError("Source must identify the expected exchange, date and final cash-market file.")
    return url, final_name


def retry_after(value, now):
    try:
        if value.isdigit() and len(value) <= 12:
            return timedelta(seconds=int(value))
        when = parsedate_to_datetime(value)
        return max(when - now, timedelta()) if when.utcoffset() is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def download(url, now):
    try:
        with httpx.stream("GET", url, timeout=20, follow_redirects=False) as response:
            code = response.status_code
            if code in (404, 410):
                raise DownloadError("Waiting for the final EOD file (source returned HTTP "+str(code)+").", pending=True)
            if code in (429, 503):
                raise DownloadError(f"Download source returned HTTP {code}; retry delayed.",
                                    wait=retry_after(response.headers.get("retry-after", ""), now) or timedelta(hours=1))
            if code != 200:
                raise DownloadError(f"Authorized source returned HTTP {code}.",
                                    terminal=code in (401, 403) or 300 <= code < 400)
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ValueError("Downloaded file exceeded size limit.")
            if not body:
                raise ValueError("Source returned an empty file.")
            return bytes(body)
    except httpx.ProxyError as error:
        status = re.search(r"\b[45]\d\d\b", str(error))
        raise DownloadError("Outbound download proxy rejected the connection" +
                            (f" (HTTP {status[0]})." if status else "."), terminal=True) from error
    except httpx.TimeoutException as error:
        raise DownloadError("Download timed out.") from error
    except httpx.RequestError as error:
        raise DownloadError("Could not connect to the authorized download source.") from error


def final_csv(name, payload):
    if not name.lower().endswith(".zip"):
        return payload
    with ZipFile(BytesIO(payload)) as archive:
        expected = name[:-4].casefold()
        members = archive.infolist()
        if len(members) != 1 or members[0].filename.casefold() != expected or members[0].file_size > MAX_BYTES:
            raise ValueError("ZIP must contain only the corresponding final cash-market CSV.")
        return archive.read(members[0])


def validate_nse(content, day):
    mapping = daily_mapping("NSE", day)
    reader = csv.DictReader(StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    headers = reader.fieldnames or []
    needed = set(mapping["columns"].values()) | set(mapping["require"])
    if len(headers) != len(set(headers)) or not needed.issubset(headers):
        raise ValueError("Final NSE file has invalid or missing headers.")
    count = 0
    for row in reader:
        if not any(row.values()):
            continue
        if (None in row or any(item is None for item in row.values()) or
                tuple(row[field] for field in ("Src", "Sgmt", "TradDt", "BizDt")) != ("NSE", "CM", day, day)):
            raise ValueError("Final NSE file has a mismatched exchange, trade date or segment.")
        if all(row[field] in allowed for field, allowed in mapping["require"].items()):
            try:
                daily_values({field: row[column].strip() for field, column in mapping["columns"].items()})
            except ValueError:
                continue
            count += 1
    if not count:
        raise ValueError("Final NSE file has no eligible equity quotes.")
    return mapping


def import_final(exchange, day, name, payload):
    content = final_csv(name, payload)
    if exchange == "BSE":
        identities = defaultdict(set)
        accepted, rejected, _ = parse_daily(content, day, identities)
        # Existing BSE observed-quote importer applies when there is no listing master.
        filename = name[:-4] if name.lower().endswith(".zip") else name
        signature = sha256(content).hexdigest()
        append_sessions({day: (filename, signature, content, accepted, rejected, None)}, identities, backup_first=False)
    else:
        mapping = validate_nse(content, day)
        raw = stage_daily(root() / "raw" / "nse", name, payload)
        import_file(raw, exchange="NSE", kind="daily", day=day, config=mapping, require_quotes=True)


def quote_days(session, exchange):
    return list(session.scalars(select(Quote.day).join(Listing).where(Listing.exchange == exchange)
                                .distinct().order_by(Quote.day.desc())))


def hours(exchange, day):
    return scheduled_session(day, read_calendar(exchange, day.year))


def claim(session, exchange, config, now):
    session.execute(text("BEGIN IMMEDIATE"))
    cutoff = now.date() - timedelta(days=LOOKBACK - 1)
    published = quote_days(session, exchange)
    job = session.get(ExchangeRun, exchange)
    if not job:
        start = (date.fromisoformat(config["start_from"]) if config.get("start_from") else
                 date.fromisoformat(published[0]) + timedelta(days=1) if published else now.date())
        job = ExchangeRun(exchange=exchange, start=start.isoformat())
        session.add(job)
    if job.next_at and datetime.fromisoformat(job.next_at) > now:
        return None
    candidates = [day for day in schedule_days(max(cutoff, date.fromisoformat(job.start)), now.date())
                  if day.isoformat() not in published]
    previous = {row.day: row for row in session.scalars(select(DailyRun)
                .where(DailyRun.exchange == exchange, DailyRun.day >= cutoff.isoformat()))}
    candidates.sort(key=lambda day: (previous[day.isoformat()].attempts if day.isoformat() in previous else 0, day))
    for day in candidates:
        schedule = hours(exchange, day)
        if not schedule or datetime.combine(day, schedule[2], IST) + PUBLICATION_DELAY > now:
            continue
        if exchange == "NSE" and not master_snapshot(session, exchange, day.isoformat()):
            continue
        stamp = day.isoformat()
        row = previous.get(stamp)
        if row and (row.state == "Failed" or datetime.fromisoformat(row.next_at) > now):
            continue
        if not row:
            row = DailyRun(exchange=exchange, day=stamp, attempts=0, state="", message="", next_at="")
            session.add(row)
        row.attempts += 1
        row.state, row.message = "Checking", "Checking for the final EOD file."
        row.next_at = job.next_at = (now + INTERVAL).isoformat()
        return day
    return None


def run_exchange(exchange, now, fetch):
    config, reason = config_for(exchange)
    if reason:
        return reason
    if read_calendar(exchange, now.year) is None and not read_calendar(exchange, now.year - 1):
        return "Official exchange calendar is unavailable. Manual import is available."
    with Session(engine("real")) as session, session.begin():
        day = claim(session, exchange, config, now)
    if not day:
        return "No import due."
    state, message, wait = "Imported", "Final EOD quotes imported.", None
    started = monotonic()
    try:
        url, name = source_url(exchange, day, config)
        import_final(exchange, day.isoformat(), name, fetch(url, now))
    except DownloadError as error:
        state = "Failed" if error.terminal else "Waiting" if error.pending else "Retrying"
        message, wait = str(error), error.wait
    except (OSError, ValueError, BadZipFile, csv.Error, sqlite3.Error) as error:
        state, message = "Retrying", str(error)
    with Session(engine("real")) as session, session.begin():
        session.execute(text("BEGIN IMMEDIATE"))
        job = session.get(ExchangeRun, exchange)
        row = session.get(DailyRun, (exchange, day.isoformat()))
        if state != "Imported" and row.attempts >= RETRIES:
            state, message = "Failed", f"{message} Retry limit reached; manual import is available."
        row.state, row.message = state, message
        if wait:
            row.next_at = job.next_at = (now + timedelta(seconds=monotonic() - started) + max(INTERVAL, wait)).isoformat()
    return f"{day} · {state} · {message}"


def run_once(now=None, fetch=None):
    now = (now or datetime.now(IST)).astimezone(IST)
    results = {}
    for exchange in VENUES:
        try:
            results[exchange] = run_exchange(exchange, now, fetch or download)
        except Exception as error:
            # An invalid calendar, filesystem or provider failure must not skip the other exchange.
            results[exchange] = f"Import check failed: {error}"
    return results


def exchange_status(session, exchange, now):
    dates = quote_days(session, exchange)
    latest = dates[0] if dates else None
    stamp = now.date().isoformat()
    config, reason = config_for(exchange)
    row = session.get(DailyRun, (exchange, stamp))
    queued = session.scalar(select(DailyRun).where(DailyRun.exchange == exchange, DailyRun.state != "Imported")
                            .order_by(DailyRun.day.desc()).limit(1))
    job = session.get(ExchangeRun, exchange)
    if not reason:
        try:
            schedule = hours(exchange, now.date())
            if schedule is None:
                reason = "Official exchange calendar is unavailable for this date. Manual import is available."
            elif not schedule:
                reason = "Scheduled market holiday or weekend."
            elif latest == stamp:
                reason = "Today’s final EOD quotes imported."
            elif exchange == "NSE" and not master_snapshot(session, exchange, stamp):
                reason = "NSE listing master is required before importing quotes."
            elif now < datetime.combine(now.date(), schedule[2], IST) + PUBLICATION_DELAY:
                reason = "Waiting for the post-close publication window."
            elif row:
                reason = row.message
            else:
                reason = "Waiting for today’s EOD file."
        except (OSError, ValueError, KeyError, TypeError):
            reason = "Official exchange calendar is invalid. Manual import is available."
    past = queued if queued and queued.day != latest and queued.day != stamp and queued.day not in dates else None
    intraday = session.scalar(select(func.max(IntradayBar.timestamp)).join(Listing)
                              .where(Listing.exchange == exchange))
    return {"exchange": exchange, "last_imported": latest, "latest_intraday_at": intraday, "message": reason,
            "next_check": job.next_at if config and job and job.next_at and job.next_at > now.isoformat() else None,
            "pending": f"{past.day}: {past.message}" if config and past else None}


@router.get("/eod-import-status")
def status():
    now = datetime.now(IST)
    with Session(engine("real")) as session:
        return {"today": now.date().isoformat(),
                "exchanges": [exchange_status(session, exchange, now) for exchange in VENUES]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    now = datetime.now(IST)
    database = root().resolve() / "real.sqlite3"
    print(f"{now.isoformat()} · EOD check · SQLite {database}", flush=True)
    if not database.is_file():
        parser.exit(1, "Existing Imported database missing. Set ATLAS_DATA_DIR to the app’s data directory.\n")
    result = run_once(now)
    for exchange, message in result.items():
        print(f"{datetime.now(IST).isoformat()} · {exchange}: {message}")
    from atlas.notifications import evaluate
    with Session(engine("real")) as session:
        evaluate(session, datetime.now(IST))
    if any("· Failed ·" in message or message.startswith("Import check failed") for message in result.values()):
        parser.exit(1)


if __name__ == "__main__":
    main()
