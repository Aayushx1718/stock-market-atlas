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
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter
import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from atlas.backfill import daily_mapping
from atlas.bse_archive import append_sessions, parse_daily, stage_daily
from atlas.db import Base, IntradayBar, Listing, Quote, Source, Member, Coverage, engine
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
        item = json.loads(path.read_text(encoding="utf-8-sig")).get(exchange)
        if item is None:
            return None, "Automatic download source is not configured for this exchange."
        if not isinstance(item, dict):
            raise ValueError()
        if item.get("authorized") is not True:
            return None, "Automated download permission has not been confirmed for this exchange."
        if item.get("start_from"):
            date.fromisoformat(item["start_from"])
        if item.get("inbox") is True:
            if "url_template" in item:
                raise ValueError()
        else:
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


def inbox_file(exchange, day):
    folder = root() / "eod-inbox" / exchange
    stamp = day.strftime("%Y%m%d")
    files = [p for p in folder.glob("*") if p.is_file() and (m := FINAL.fullmatch(p.name))
             and m[1].upper() == exchange and m[2] == stamp]
    if not files:
        raise DownloadError("Waiting for final file in eod-inbox/" + exchange, pending=True)
    if len(files) != 1 or files[0].stat().st_size > MAX_BYTES:
        raise ValueError("Supply a single final CSV or ZIP within the size limit.")
    return files[0].name, files[0].read_bytes()


def refresh_master(exchange, now):
    # Only operator-verified, effective-dated complete snapshots. No date inference.
    folder = root() / "eod-inbox" / exchange
    for path in sorted(folder.glob("master-????-??-??.csv")):
        effective = date.fromisoformat(path.stem[7:])
        if effective > now.date():
            continue
        with Session(engine("real")) as session:
            latest = master_snapshot(session, exchange)
            if latest and latest.day >= effective.isoformat():
                continue
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Listing master exceeded size limit.")
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream, strict=True)
            segments = set()
            for row in rows:
                key = row.get("key") or ""
                if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", row.get("isin") or "") or (
                        exchange == "BSE" and not re.fullmatch(r"[0-9]{6}", key)) or (
                        exchange == "NSE" and key != row.get("symbol")):
                    raise ValueError("Check master exchange keys and ISINs.")
                segments.add(row.get("segment"))
            if segments != {"Mainboard", "SME"}:
                raise ValueError("Supply a complete Mainboard and SME master.")
        import_file(path, exchange=exchange, kind="master", day=effective.isoformat())


def validate_nse(content, day):
    mapping = daily_mapping("NSE", day)
    reader = csv.DictReader(StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    headers = reader.fieldnames or []
    needed = set(mapping["columns"].values()) | set(mapping["require"]) | {"ISIN"}
    if len(headers) != len(set(headers)) or not needed.issubset(headers):
        raise ValueError("Final NSE file has invalid or missing headers.")
    count = 0
    seen = set()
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
            key = row["TckrSymb"].strip()
            if key in seen:
                raise ValueError("Ambiguous duplicate eligible NSE symbol.")
            seen.add(key)
            count += 1
    if not count:
        raise ValueError("Final NSE file has no eligible equity quotes.")
    return mapping


def import_final(exchange, day, name, payload):
    content = final_csv(name, payload)
    if exchange == "BSE":
        identities = defaultdict(set)
        accepted, rejected, _ = parse_daily(content, day, identities)
        if any(row["reason"].startswith("Duplicate") for row in rejected):
            raise ValueError("Ambiguous duplicate BSE security code.")
        # Existing BSE observed-quote importer applies when there is no listing master.
        filename = name[:-4] if name.lower().endswith(".zip") else name
        signature = sha256(content).hexdigest()
        append_sessions({day: (filename, signature, content, accepted, rejected, None)}, identities, backup_first=False, strict_identity=True)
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
    candidates.sort(key=lambda day: (day != now.date() or day.isoformat() in previous,
                     previous[day.isoformat()].attempts if day.isoformat() in previous else 0, -day.toordinal()))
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
    if config.get("master_inbox") is True:
        refresh_master(exchange, now)
    if read_calendar(exchange, now.year) is None and not read_calendar(exchange, now.year - 1):
        return "Official exchange calendar is unavailable. Manual import is available."
    with Session(engine("real")) as session, session.begin():
        day = claim(session, exchange, config, now)
    if not day:
        with Session(engine("real")) as session:
            status = exchange_status(session, exchange, now)
            return status["message"]
    state, message, wait = "Imported", "Final EOD quotes imported.", None
    try:
        if config.get("inbox") is True:
            name, payload = inbox_file(exchange, day)
        else:
            url, name = source_url(exchange, day, config)
            payload = fetch(url, now)
        import_final(exchange, day.isoformat(), name, payload)
    except DownloadError as error:
        state = "Failed" if error.terminal else "Waiting" if error.pending else "Retrying"
        message, wait = str(error), error.wait
    except (OSError, RuntimeError, ValueError, BadZipFile, csv.Error, sqlite3.Error) as error:
        state, message = "Retrying", str(error)
    with Session(engine("real")) as session, session.begin():
        session.execute(text("BEGIN IMMEDIATE"))
        job = session.get(ExchangeRun, exchange)
        row = session.get(DailyRun, (exchange, day.isoformat()))
        if state == "Waiting" and row.attempts >= RETRIES:
            wait = INTERVAL if config.get("inbox") else timedelta(hours=3)
        if state == "Retrying" and row.attempts >= RETRIES:
            state, message = "Failed", f"{message} Retry limit reached; manual import is available."
        row.state, row.message = state, message
        if wait:
            row.next_at = (now + max(INTERVAL, wait)).isoformat()
            if state != "Waiting":
                job.next_at = row.next_at
    return f"{day} · {state} · {message}"


def refresh_reviews():
    """Only files explicitly placed in the reviewed inbox by an authorized operator."""
    from atlas.disclosures import append_bundle
    folder = root() / "eod-inbox" / "reviewed"
    for path in sorted(folder.glob("*.json")):
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Reviewed bundle exceeds size limit.")
        digest = sha256(path.read_bytes()).hexdigest()
        marker = folder / (digest + ".done")
        if not marker.exists():
            output = append_bundle(path)
            marker.write_text(output.name, encoding="ascii")


def run_once(now=None, fetch=None):
    now = (now or datetime.now(IST)).astimezone(IST)
    results = {}
    for exchange in VENUES:
        try:
            results[exchange] = run_exchange(exchange, now, fetch or download)
        except Exception as error:
            # An invalid calendar, filesystem or provider failure must not skip the other exchange.
            results[exchange] = f"Import check failed: {error}"
    if any((config_for(x)[0] or {}).get("reviewed_inbox") is True for x in VENUES):
        try:
            refresh_reviews()
        except (ValueError, OSError):
            results["Reviewed files"] = "Import check failed: check reviewed files, dates and listing identities."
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
    master = master_snapshot(session, exchange, stamp)
    coverage = session.get(Coverage, (exchange, latest)) if latest else None
    basis = session.get(Source, coverage.master_id) if coverage else None
    priced = select(Quote).join(Listing).where(Listing.exchange == exchange, Quote.day == latest)
    sources = session.execute(select(Source.filename, Source.imported_at).where(Source.id.in_(
        priced.with_only_columns(Quote.source_id, maintain_column_froms=True)))).all()
    files = sorted({row.filename for row in sources})
    expected = matched = None
    if basis and basis.kind == "master":
        members = select(Member.listing_id).where(Member.source_id == basis.id)
        expected = session.scalar(select(func.count()).select_from(members.subquery()))
        matched = session.scalar(select(func.count()).select_from(
            priced.where(Quote.listing_id.in_(members)).subquery()))
    return {"last_imported_at": max((row.imported_at for row in sources), default=None),
            "source_files": files, "priced": session.scalar(select(func.count()).select_from(priced.subquery())),
            "master_listings": expected, "matched": matched, "master_effective": (master.day or None) if master else None,
            "master_file": master.filename if master else None,
            "mode": ("inbox" if config.get("inbox") else "https") if config else "manual",
            "exchange": exchange, "last_imported": latest, "latest_intraday_at": intraday, "message": reason,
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
    parser.add_argument("--status", action="store_true", help="Show configuration and coverage without downloading")
    args = parser.parse_args()
    now = datetime.now(IST)
    database = root().resolve() / "real.sqlite3"
    print(f"{now.isoformat()} · EOD check · SQLite {database}", flush=True)
    if not database.is_file():
        parser.exit(1, "Existing Imported database missing. Set ATLAS_DATA_DIR to the app’s data directory.\n")
    if args.status:
        print(json.dumps(status(), indent=2))
        return
    result = run_once(now)
    for exchange, message in result.items():
        print(f"{datetime.now(IST).isoformat()} · {exchange}: {message}")
    if not any(config_for(x)[0] for x in VENUES):
        parser.exit(2, "No authorized EOD source configured. Run python -m atlas.setup_eod --help.\n")
    from atlas.notifications import evaluate
    with Session(engine("real")) as session:
        evaluate(session, datetime.now(IST))
    if any("· Failed ·" in message or message.startswith("Import check failed") for message in result.values()):
        parser.exit(1)


if __name__ == "__main__":
    main()
