import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from atlas.identifiers import as_of as effective_id
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from atlas.db import Coverage, Listing, MasterDownload, Member, OfficialMaster, Quote, Rejection, Source, engine

FIELDS = {
    "master": {"key", "symbol", "company", "isin", "segment"},
    "daily": {"key", "date", "open", "high", "low", "close", "volume"},
}


def iso_day(value):
    day = date.fromisoformat(value).isoformat()
    if day != value:
        raise ValueError("Expected a date in YYYY-MM-DD form")
    return day


def csv_file(path, payload):
    if path.suffix.lower() == ".csv":
        return path.name, payload
    if path.suffix.lower() != ".zip":
        raise ValueError("Expected a CSV or ZIP file")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()
                   and entry.filename.lower().endswith(".csv")]
        if len(entries) != 1:
            raise ValueError("ZIP must contain exactly one CSV member")
        return f"{path.name} / {entries[0].filename}", archive.read(entries[0])


def mapping_for(kind, config):
    if config is None:
        return {field: field for field in FIELDS[kind]}, {}
    if not isinstance(config, dict) or set(config) - {"columns", "segments", "require"}:
        raise ValueError("Mapping must contain columns and may contain segments and require")
    columns = config.get("columns")
    if (not isinstance(columns, dict) or set(columns) != FIELDS[kind]
            or any(not isinstance(value, str) or not value for value in columns.values())
            or len(set(columns.values())) != len(columns) - (
                kind == "master" and columns["key"] == columns["symbol"]
            )):
        raise ValueError(f"Map each required field to a distinct header (master key and symbol may share one): {', '.join(sorted(FIELDS[kind]))}")
    segments = config.get("segments", {})
    if (not isinstance(segments, dict) or (segments and kind != "master")
            or any(value not in ("Mainboard", "SME") for value in segments.values())):
        raise ValueError("Segment mappings must resolve to Mainboard or SME")
    return columns, segments


def validate_value_rules(rules, headers):
    if not isinstance(rules, dict):
        raise ValueError("Row value rules must be an object keyed by source header")
    for header, allowed in rules.items():
        if (header not in headers or not isinstance(allowed, list) or not allowed
                or any(not isinstance(value, str) or not value.strip() for value in allowed)):
            raise ValueError(f"Invalid value rule or absent CSV header: {header}")
    return {headers.index(header): set(allowed) for header, allowed in rules.items()}


def master_snapshot(session, exchange, day=None):
    # An empty source day represents an unknown effective date.
    statement = select(Source).where(Source.exchange == exchange, Source.kind == "master")
    if day:
        statement = statement.where(Source.day <= day)
    return session.scalar(statement.order_by(Source.day.desc(), Source.id.desc()).limit(1))


def listing_snapshot(session, exchange, day=None):
    master = master_snapshot(session, exchange, day)
    if master:
        return master
    statement = select(Source).where(Source.exchange == exchange, Source.kind == "observed")
    if day:
        statement = statement.where(Source.day <= day)
    return session.scalar(statement.order_by(Source.day.desc(), Source.id.desc()).limit(1))


def master_row(session, source, existing, seen, row, segments):
    key = row["key"]
    symbol, company = row["symbol"], row["company"]
    isin = row["isin"].upper() or None
    segment = segments.get(row["segment"], row["segment"] if not segments else "")
    if not symbol or not company or segment not in ("Mainboard", "SME"):
        raise ValueError("Company, symbol and a recognized equity segment are required")
    if isin and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin):
        raise ValueError("Invalid ISIN format")
    seen_keys, seen_isins = seen
    if key in seen_keys:
        raise ValueError("Duplicate listing key in master")
    listing = existing.get(key)
    if listing and listing.isin and isin and listing.isin != isin and effective_id(source.exchange, key, listing.isin, source.day) != isin:
        raise ValueError("Listing key already belongs to a different ISIN")
    effective_isin = isin or (listing.isin if listing else None)
    if effective_isin and effective_isin in seen_isins:
        raise ValueError("Duplicate ISIN within exchange master")
    if listing is None:
        listing = Listing(exchange=source.exchange, key=key, isin=isin)
        session.add(listing)
        session.flush()
        existing[key] = listing
    if listing.isin is None and isin:
        listing.isin = isin
    seen_keys.add(key)
    if effective_isin:
        seen_isins.add(effective_isin)
    session.add(Member(source_id=source.id, listing_id=listing.id,
                       company=company, symbol=symbol, segment=segment))


def daily_values(row):
    prices = {}
    for field in ("open", "high", "low", "close"):
        if not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,8})?", row[field]):
            raise ValueError(f"{field.capitalize()} must be a positive decimal")
        value = Decimal(row[field])
        if value <= 0:
            raise ValueError(f"{field.capitalize()} must be a positive decimal")
        prices[field] = value
    if not (prices["low"] <= min(prices["open"], prices["close"])
            <= max(prices["open"], prices["close"]) <= prices["high"]):
        raise ValueError("Open and close must fall within the low–high range")
    if not re.fullmatch(r"[0-9]{1,19}", row["volume"]) or int(row["volume"]) > 2**63 - 1:
        raise ValueError("Volume must be a nonnegative integer within SQLite range")
    volume = int(row["volume"])
    return prices, volume


def daily_row(session, source, expected, seen, row, prior):
    key = row["key"]
    if iso_day(row["date"]) != source.day:
        raise ValueError("Row date differs from the requested trade date")
    listing_id = expected.get(key)
    if listing_id is None:
        raise ValueError("Listing key is absent from the applicable exchange master")
    prices, volume = daily_values(row)
    if listing_id in seen:
        raise ValueError("Duplicate quote row in this file")
    previous = prior.get(listing_id)
    if previous and (previous.volume != volume or any(Decimal(getattr(previous, field)) != value
                     for field, value in prices.items())):
        raise ValueError("Conflicting quote already imported for this listing and date")
    if not previous:
        session.add(Quote(listing_id=listing_id, day=source.day, volume=volume,
                          source_id=source.id, **{field: format(value, "f") for field, value in prices.items()}))
    seen.add(listing_id)


def record_official_master(session, source, files):
    segments = set(session.scalars(select(Member.segment).where(Member.source_id == source.id).distinct()))
    if segments != {"Mainboard", "SME"}:
        raise ValueError("An official full equity master must contain both Mainboard and SME")
    evidence = json.dumps(sorted(set(files)))
    verification = session.get(OfficialMaster, source.id)
    if verification is None:
        session.add(OfficialMaster(source_id=source.id, files=evidence))
    elif verification.files != evidence:
        raise ValueError("This snapshot already has different official master provenance")


def import_file(path, *, exchange, kind, day, dataset="real", config=None,
                downloaded_on=None, download_time_zone=None, official_files=(), require_quotes=False):
    if exchange not in ("NSE", "BSE") or kind not in FIELDS:
        raise ValueError("Choose NSE or BSE and master or daily")
    if official_files and (kind != "master" or dataset != "real"):
        raise ValueError("Official master provenance is only valid for real listing masters")
    if day is not None:
        iso_day(day)
    elif kind != "master" or not downloaded_on:
        raise ValueError("An unknown effective date requires master download metadata")
    if downloaded_on:
        iso_day(downloaded_on)
        if kind != "master" or not download_time_zone:
            raise ValueError("Download metadata requires a master and a recorded time zone")
    elif download_time_zone:
        raise ValueError("A download time zone requires a download date")
    day = day or ""
    path = Path(path)
    columns, segments = mapping_for(kind, config)
    name, payload = csv_file(path, path.read_bytes())
    requirements = config.get("require", {}) if config else {}
    context_fields = [exchange, kind, day, columns, segments]
    if requirements:
        context_fields.append(requirements)
    context = json.dumps(context_fields, sort_keys=True).encode()
    signature = hashlib.sha256(context + b"\0" + payload).hexdigest()
    reader = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    headers = next(reader, [])
    if len(headers) != len(set(headers)) or not set(columns.values()).issubset(headers):
        raise ValueError(f"Invalid CSV headers. Required: {', '.join(sorted(columns.values()))}")
    positions = {field: headers.index(header) for field, header in columns.items()}
    checks = validate_value_rules(requirements, headers)
    with Session(engine(dataset)) as session, session.begin():
        session.execute(text("BEGIN IMMEDIATE"))
        previous = session.scalar(select(Source).where(Source.signature == signature))
        if previous:
            if require_quotes and not previous.accepted:
                raise ValueError("Existing import has no accepted quotes")
            if official_files:
                record_official_master(session, previous, official_files)
            rejected = session.scalar(select(func.count()).select_from(Rejection)
                                      .where(Rejection.source_id == previous.id))
            return {"duplicate": True, "accepted": previous.accepted, "rejected": rejected}
        master = master_snapshot(session, exchange, day) if kind == "daily" else None
        coverage = session.get(Coverage, (exchange, day)) if kind == "daily" else None
        if kind == "master" and session.scalar(select(Source.id).where(
                Source.kind == "master", Source.exchange == exchange, Source.day == day)):
            raise ValueError("A different master snapshot already exists for this exchange and effective date (including unknown)")
        if coverage and session.get(Source, coverage.master_id).kind == "observed":
            if not master:
                raise ValueError("An observed quote file does not supply an exchange master")
            coverage.master_id = master.id
        if kind == "daily" and not master and not coverage:
            raise ValueError("Import an exchange master effective on or before this date first")
        source = Source(signature=signature, exchange=exchange, kind=kind, day=day,
                        filename=name, imported_at=datetime.now(timezone.utc).isoformat())
        session.add(source)
        session.flush()
        if downloaded_on:
            session.add(MasterDownload(source_id=source.id, downloaded_on=downloaded_on,
                                       time_zone=download_time_zone))
        if kind == "master":
            existing = {listing.key: listing for listing in session.scalars(
                select(Listing).where(Listing.exchange == exchange))}
            seen, seen_isins = set(), set()
        else:
            if coverage is None:
                coverage = Coverage(exchange=exchange, day=day, master_id=master.id)
                session.add(coverage)
            expected = dict(session.execute(select(Listing.key, Listing.id).join(Member)
                            .where(Member.source_id == coverage.master_id)).all())
            seen = set()
        if require_quotes and kind == "daily":
            if "ISIN" not in headers:
                raise ValueError("Missing ISIN column in final file")
            isins = dict(session.execute(select(Listing.key, Listing.isin).where(
                Listing.exchange == exchange)).all())
        if kind == "daily":
            prior = {q.listing_id: q for q in session.scalars(select(Quote).join(Listing).where(
                Quote.day == day, Listing.exchange == exchange))}
        accepted = rejected = conflicts = 0
        for cells in reader:
            if not cells or all(not cell.strip() for cell in cells):
                continue
            key = cells[positions["key"]].strip() if len(cells) > positions["key"] else ""
            try:
                if len(cells) != len(headers) or not key:
                    raise ValueError("Wrong column count or missing listing key")
                for index, allowed in checks.items():
                    if cells[index].strip() not in allowed:
                        raise ValueError(f"Unexpected value for {headers[index]}")
                row = {field: cells[index].strip() for field, index in positions.items()}
                if kind == "master":
                    master_row(session, source, existing, (seen, seen_isins), row, segments)
                else:
                    if require_quotes and key in expected and isins.get(key) and cells[headers.index("ISIN")].strip() != effective_id(exchange, key, isins[key], day):
                        conflicts += 1
                        raise ValueError(f"ISIN mismatch for {exchange} {key}. Check the listing master.")
                    daily_row(session, source, expected, seen, row, prior)
                accepted += 1
            except ValueError as error:
                session.add(Rejection(source_id=source.id, row_number=reader.line_num,
                                      key=key, reason=str(error)))
                rejected += 1
        if conflicts and conflicts * 20 >= accepted + conflicts:
            raise ValueError("ISIN mismatch on at least 5% of matched rows. Check the master.")
        if require_quotes and not accepted:
            raise ValueError("No matched eligible quotes. Check the final file and exchange listing master.")
        if kind == "master" and (rejected or not accepted):
            raise ValueError(f"Master snapshot must be complete: {accepted} valid, {rejected} rejected rows")
        if official_files:
            record_official_master(session, source, official_files)
        source.accepted = accepted
        return {"duplicate": False, "accepted": accepted, "rejected": rejected}


def main():
    parser = argparse.ArgumentParser(description="Import an explicitly mapped Atlas CSV or ZIP")
    parser.add_argument("kind", choices=FIELDS)
    parser.add_argument("exchange", choices=["NSE", "BSE"])
    parser.add_argument("day", help="Master effective date (YYYY-MM-DD or unknown) or daily trade date (YYYY-MM-DD)")
    parser.add_argument("file", type=Path)
    parser.add_argument("--mapping", type=Path, help="JSON mapping verified against the source schema")
    parser.add_argument("--downloaded-on")
    parser.add_argument("--download-time-zone")
    parser.add_argument("--official-part", action="append", nargs=2, default=[], type=Path,
                        metavar=("RAW_EXPORT", "MAPPING_JSON"),
                        help="Reproduce the complete master from the original official exports")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    try:
        config = json.loads(args.mapping.read_text(encoding="utf-8-sig")) if args.mapping else None
        if args.official_part:
            from atlas.prepare import prepare_master

            if args.kind != "master" or config is not None or args.demo:
                raise ValueError("Official parts require a canonical real master")
            prepared = prepare_master(args.official_part, official_exchange=args.exchange)
            _, payload = csv_file(args.file, args.file.read_bytes())
            if payload != prepared.encode("utf-8"):
                raise ValueError("Prepared master differs from the supplied official parts")
        report = import_file(args.file, exchange=args.exchange, kind=args.kind, day=None if args.day == "unknown" else args.day,
                             dataset="demo" if args.demo else "real", config=config,
                             downloaded_on=args.downloaded_on, download_time_zone=args.download_time_zone,
                             official_files=[path.name for path, _ in args.official_part])
        print(json.dumps(report))
    except (ValueError, OSError, csv.Error, zipfile.BadZipFile, RuntimeError) as error:
        parser.exit(1, f"Import failed: {error}\n")


if __name__ == "__main__":
    main()
