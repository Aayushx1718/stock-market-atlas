"""Import authorized, completed intraday OHLCV bars into the real dataset."""
import argparse
import csv
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from atlas.dashboard import official_file
from atlas.db import IntradayBar, Listing, Member, engine
from atlas.importer import master_snapshot

IST = timezone(timedelta(hours=5, minutes=30))
PRICES = ("open", "high", "low", "close")
REQUIRED = {"exchange", "timestamp", "volume", *PRICES}
IDENTIFIERS = {"symbol", "instrument_id", "key"}


def listing_ids(session, exchange, day):
    snapshot = master_snapshot(session, exchange, day)
    symbols, instruments, keys = (defaultdict(set) for _ in range(3))
    if snapshot:
        _, source_rows = official_file(exchange, day)
        official_ids = defaultdict(set)
        for row in source_rows:
            if row["FinInstrmTp"] == "STK" and row["FinInstrmId"]:
                official_ids[(row["TckrSymb"].upper(), row["ISIN"])].add(row["FinInstrmId"])
        for listing, member in session.execute(select(Listing, Member).join(Member)
                                                .where(Member.source_id == snapshot.id)):
            symbols[member.symbol.upper()].add(listing.id)
            keys[listing.key.upper()].add(listing.id)
            if exchange == "BSE":
                instruments[listing.key].add(listing.id)
            else:
                for instrument in official_ids[(member.symbol.upper(), listing.isin)]:
                    instruments[instrument].add(listing.id)
    return {"symbol": symbols, "instrument_id": instruments, "key": keys}


def parse_bar(row, interval):
    if None in row or any(value is None for value in row.values()):
        raise ValueError("Wrong number of columns")
    instant = datetime.fromisoformat(row["timestamp"].strip())
    if instant.utcoffset() is None:
        raise ValueError("Timestamp must contain a UTC offset")
    stamp = instant.astimezone(IST)
    minute = stamp.hour * 60 + stamp.minute
    if stamp.second or stamp.microsecond or minute % interval or not 555 < minute <= 930:
        raise ValueError("Use completed, interval-aligned bars in the regular 09:15–15:30 IST session")
    exchange = row["exchange"].strip().upper()
    if exchange not in ("NSE", "BSE"):
        raise ValueError("Exchange must be NSE or BSE")
    prices = {field: Decimal(row[field].strip()) for field in PRICES}
    volume = int(row["volume"].strip())
    if (not all(value.is_finite() and 0 < value < 10**15 for value in prices.values())
            or not prices["low"] <= min(prices["open"], prices["close"])
            <= max(prices["open"], prices["close"]) <= prices["high"]
            or not 0 <= volume < 2**63):
        raise ValueError("Invalid OHLCV")
    return exchange, stamp, prices, volume


def import_bars(path, interval):
    if interval not in (1, 5):
        raise ValueError("Choose a 1- or 5-minute interval")
    inserted = duplicates = 0
    lookup = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as stream, Session(engine("real")) as session, session.begin():
        reader = csv.DictReader(stream, strict=True)
        columns = reader.fieldnames or []
        if not REQUIRED.issubset(columns) or not IDENTIFIERS.intersection(columns) or len(columns) != len(set(columns)):
            raise ValueError("Expected exchange, timestamp, OHLCV and symbol, instrument_id or key")
        session.execute(text("BEGIN IMMEDIATE"))
        intervals = {(listing_id, day): value for listing_id, day, value in session.execute(
            select(IntradayBar.listing_id, IntradayBar.day, IntradayBar.interval).distinct())}
        for row in reader:
            try:
                exchange, stamp, prices, volume = parse_bar(row, interval)
                day = stamp.date().isoformat()
                if (exchange, day) not in lookup:
                    lookup[exchange, day] = listing_ids(session, exchange, day)
                matches = [lookup[exchange, day][field].get(row[field].strip().upper(), set())
                           for field in sorted(IDENTIFIERS.intersection(row)) if row[field].strip()]
                ids = set.intersection(*matches) if matches else set()
                if len(ids) != 1:
                    raise ValueError("Identifier is unknown, ambiguous, or conflicts with the imported listing master")
                listing_id = ids.pop()
                if intervals.setdefault((listing_id, day), interval) != interval:
                    raise ValueError("This listing already has a different bar interval on this date")
                timestamp = stamp.isoformat()
                existing = session.get(IntradayBar, (listing_id, timestamp))
                if existing:
                    if existing.volume != volume or any(Decimal(getattr(existing, key)) != value
                                                        for key, value in prices.items()):
                        raise ValueError("Conflicting OHLCV for an existing bar")
                    duplicates += 1
                    continue
                session.add(IntradayBar(listing_id=listing_id, timestamp=timestamp, day=day, interval=interval,
                                        volume=volume, **{key: str(value) for key, value in prices.items()}))
                inserted += 1
            except (ValueError, InvalidOperation, OverflowError) as error:
                raise ValueError(f"Line {reader.line_num}: {error}") from error
        if not inserted and not duplicates:
            raise ValueError("CSV contains no bars")
    return inserted, duplicates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--interval", type=int, choices=(1, 5), required=True, help="Completed bar interval in minutes")
    args = parser.parse_args()
    try:
        inserted, duplicates = import_bars(args.file, args.interval)
    except (ValueError, OSError, csv.Error) as error:
        parser.exit(1, f"Import failed: {error}\n")
    print(f"Imported {inserted} bars. Skipped {duplicates} identical bars.")


if __name__ == "__main__":
    main()
