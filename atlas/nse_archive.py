"""Validate and append a local NSE bhavcopy bundle to the Atlas database."""
import argparse
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
from zipfile import BadZipFile, ZipFile

from atlas.backfill import FILE, daily_mapping
from atlas.importer import csv_file, import_file


def validated_sessions(path):
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate paths in the bundle")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["report"] != "CM-UDiFF Common Bhavcopy Final (zip)":
            raise ValueError("Expected the NSE final cash-market bhavcopy report")
        sessions = {}
        for entry in manifest["sessions"]:
            day = date.fromisoformat(entry["session"])
            filename = entry["file"]
            match = FILE.fullmatch(filename)
            if day in sessions or not match or match[1] != "NSE" or match[2] != day.strftime("%Y%m%d") or not filename.endswith(".zip"):
                raise ValueError(f"Invalid or duplicate session file: {filename}")
            payload = archive.read("nse/" + filename)
            if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                raise ValueError(f"Checksum mismatch: {filename}")
            with ZipFile(io.BytesIO(payload)) as daily:
                if daily.namelist() != [filename.removesuffix(".zip")]:
                    raise ValueError(f"Unexpected inner ZIP contents: {filename}")
            _, content = csv_file(Path(filename), payload)
            rows = [row for row in csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
                    if any(row.values())]
            stamp = day.isoformat()
            if len(rows) != entry["raw_rows"] or any(
                row.get("TradDt") != stamp or row.get("BizDt") != stamp or row.get("Src") != "NSE"
                for row in rows
            ):
                raise ValueError(f"Session, exchange or row count mismatch: {filename}")
            sample = [Decimal(row["ClsPric"]) for row in rows if row["TckrSymb"] == "RELIANCE" and row["SctySrs"] == "EQ"]
            if sample != [Decimal(entry["sample_RELIANCE_EQ_close"])]:
                raise ValueError(f"RELIANCE sample mismatch: {filename}")
            sessions[day] = (filename, payload, sample[0])
        expected = {"manifest.json", *(f"nse/{value[0]}" for value in sessions.values())}
        if not sessions or set(names) - {"nse/"} != expected:
            raise ValueError("Bundle contents differ from the manifest")
        calendar = manifest["calendar"]
        holidays = {date.fromisoformat(day) for day in calendar["holidays"]}
        special = date.fromisoformat(calendar["muhurat_special_session"])
        start, end = min(sessions), max(sessions)
        days = {start + timedelta(days=offset) for offset in range((end - start).days + 1)}
        scheduled = {day for day in days if day.weekday() < 5 and day not in holidays} | ({special} & days)
        if set(sessions) != scheduled:
            raise ValueError("Session dates differ from the manifest calendar")
        return sorted(sessions.items())


def append_bundle(path):
    sessions = validated_sessions(path)
    root = Path(os.environ.get("ATLAS_DATA_DIR", "data")).resolve()
    database = root / "real.sqlite3"
    raw = root / "raw" / "nse"
    raw.mkdir(parents=True, exist_ok=True)
    for _, (name, payload, _) in sessions:
        target = raw / name
        if target.exists() and target.read_bytes() != payload:
            raise ValueError(f"Existing raw file differs: {target}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = root / f"real.before-nse-{stamp}.sqlite3"
    count_sql = "SELECT COUNT(*) FROM quotes JOIN listings ON listings.id=quotes.listing_id WHERE listings.exchange='NSE' AND quotes.day=?"
    sample_sql = """SELECT quotes.close FROM quotes JOIN listings ON listings.id=quotes.listing_id
                    WHERE listings.exchange='NSE' AND listings.key='RELIANCE' AND quotes.day=?"""
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as existing:
        if not existing.execute("SELECT 1 FROM sources WHERE exchange='NSE' AND kind='master'").fetchone():
            raise ValueError("The existing Atlas database needs an NSE listing master")
        regression_day = "2026-12-04"
        regression = existing.execute(sample_sql, (regression_day,)).fetchone()
        if regression and Decimal(regression[0]) != Decimal("1341.60"):
            raise ValueError("Existing 4 December RELIANCE close differs from 1341.60")
        with sqlite3.connect(backup) as copy:
            existing.backup(copy)
        print(f"SQLite backup: {backup}")
        print("date,matched,rejected,new_quotes,status")
        added_sessions = added_quotes = 0
        for day, (name, payload, expected_close) in sessions:
            target = raw / name
            if not target.exists():
                with target.open("xb") as stream:
                    stream.write(payload)
            day = day.isoformat()
            before = existing.execute(count_sql, (day,)).fetchone()[0]
            summary = import_file(target, exchange="NSE", kind="daily", day=day, config=daily_mapping("NSE", day))
            after = existing.execute(count_sql, (day,)).fetchone()[0]
            actual = existing.execute(sample_sql, (day,)).fetchone()
            if not actual or Decimal(actual[0]) != expected_close:
                raise ValueError(f"Database RELIANCE regression failed for {day}")
            added_sessions += not summary["duplicate"]
            added_quotes += after - before
            status = "already imported" if summary["duplicate"] else "processed"
            print(f"{day},{summary['accepted']},{summary['rejected']},{after - before},{status}")
        if regression and existing.execute(sample_sql, (regression_day,)).fetchone() != regression:
            raise ValueError("Existing 4 December RELIANCE close changed")
    print(f"{len(sessions)} validated source files, {added_sessions} newly processed, {added_quotes} new quotes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    try:
        append_bundle(args.bundle)
    except (OSError, ValueError, KeyError, BadZipFile, csv.Error, sqlite3.Error) as error:
        parser.exit(1, f"NSE import stopped: {error}\n")


if __name__ == "__main__":
    main()
