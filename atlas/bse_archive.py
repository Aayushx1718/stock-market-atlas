"""Validate and append a local BSE UDiFF equity quote bundle."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from atlas.identifiers import as_of as effective_id
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from atlas.backfill import daily_mapping
from atlas.db import Coverage, Listing, Member, Quote, Rejection, Source, engine
from atlas.importer import daily_values, iso_day, master_snapshot

FILENAME = re.compile(r"bse/(BhavCopy_BSE_CM_0_0_0_(\d{8})_F_0000\.CSV)")
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
# Equity trading groups. These are a file filter, not a listing-segment mapping.
EQUITY_GROUPS = {"A", "B", "X", "XT", "T", "Z", "P", "M", "MT", "MS", "TS"}


def parse_daily(payload, day, identities):
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    columns = daily_mapping("BSE", day)["columns"]
    headers = reader.fieldnames or []
    needed = set(columns.values()) | {"Src", "Sgmt", "BizDt", "FinInstrmTp", "SctySrs", "ISIN", "TckrSymb", "FinInstrmNm"}
    if len(headers) != len(set(headers)) or not needed.issubset(headers):
        raise ValueError(f"Invalid BSE headers for {day}")
    accepted, rejected, seen = [], [], set()
    count = 0
    for row in reader:
        if not any(row.values()):
            continue
        count += 1
        if (None in row or any(value is None for value in row.values()) or
                (row["Src"], row["Sgmt"], row["TradDt"], row["BizDt"]) != ("BSE", "CM", day, day)):
            raise ValueError(f"Invalid exchange, segment or date on {day}, line {reader.line_num}")
        key = row["FinInstrmId"].strip()
        try:
            if row["FinInstrmTp"] != "STK" or row["SctySrs"] not in EQUITY_GROUPS:
                raise ValueError("Outside the BSE equity trading groups")
            if not re.fullmatch(r"[0-9]{6}", key):
                raise ValueError("Expected a six-digit BSE scrip code")
            if key in seen:
                raise ValueError("Duplicate BSE scrip code in a session")
            prices, volume = daily_values({field: row[header].strip() for field, header in columns.items()})
        except ValueError as error:
            rejected.append(dict(key=key, row_number=reader.line_num, reason=str(error)))
            continue
        seen.add(key)
        isin = row["ISIN"].strip()
        if ISIN.fullmatch(isin):
            identities[key].add(isin)
        accepted.append(dict(key=key, row_number=reader.line_num, symbol=row["TckrSymb"].strip() or key,
                             company=row["FinInstrmNm"].strip() or key, volume=volume,
                             **{field: format(value, "f") for field, value in prices.items()}))
    if not accepted:
        raise ValueError(f"No eligible BSE equity quotes for {day}")
    return accepted, rejected, count


def validated_bundle(path):
    sessions = {}
    identities = defaultdict(set)
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate archive paths")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest["source"] != "BSE India official cash-market Equity UDiFF Bhav Copy":
            raise ValueError("Expected the BSE cash-equity final bhavcopy")
        entries = manifest["sessions"]
        if not entries or manifest["missing_sessions"] or manifest["expected_sessions"] != len(entries):
            raise ValueError("Manifest does not describe a complete batch")
        if set(names) - {"bse/"} != {"manifest.json", *(entry["file"] for entry in entries)}:
            raise ValueError("Archive contents differ from the manifest")
        for entry in entries:
            day = iso_day(entry["date"])
            match = FILENAME.fullmatch(entry["file"])
            if not match or match[2] != day.replace("-", "") or day in sessions:
                raise ValueError(f"Unexpected or duplicate BSE session: {entry['file']}")
            payload = archive.read(entry["file"])
            checksum = hashlib.sha256(payload).hexdigest()
            if checksum != entry["sha256"]:
                raise ValueError(f"Checksum mismatch for {day}")
            accepted, rejected, count = parse_daily(payload, day, identities)
            if count != entry["raw_rows"]:
                raise ValueError(f"Row count mismatch for {day}")
            sample = [Decimal(row["close"]) for row in accepted if row["key"] == "500002"]
            if sample != [Decimal(entry["ABB_close"])]:
                raise ValueError(f"ABB (500002) manifest close mismatch for {day}")
            sessions[day] = (match[1], checksum, payload, accepted, rejected, sample[0])
    return dict(sorted(sessions.items())), identities


def stage_daily(raw, name, payload):
    raw.mkdir(parents=True, exist_ok=True)
    target = next((path for path in raw.iterdir() if path.name.casefold() == name.casefold()), raw / name)
    if not target.exists():
        with NamedTemporaryFile(dir=raw, prefix=".bhavcopy-", delete=False) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        temporary = Path(stream.name)
        try:
            # Publish the complete file without replacing a concurrent manual download.
            try:
                os.link(temporary, target)
            except FileExistsError:
                pass
        finally:
            temporary.unlink(missing_ok=True)
    if target.read_bytes() != payload:
        raise ValueError(f"Conflicting local raw file: {target.name}")
    return target


def append_bundle(path):
    sessions, identities = validated_bundle(path)
    results = append_sessions(sessions, identities)
    print("date,accepted,excluded,new_quotes,status")
    for row in results:
        print(",".join(map(str, row)))
    print(f"{len(sessions)} validated sessions; {sum(row[3] for row in results)} new quotes; "
          f"{sum(len(values) > 1 for values in identities.values())} scrip codes with changing ISINs in the bundle")
    print(f"ABB (BSE 500002), {max(sessions)}: {sessions[max(sessions)][-1]:.2f}")


def append_sessions(sessions, identities, *, backup_first=True, strict_identity=False):
    root = Path(os.environ.get("ATLAS_DATA_DIR", "data")).resolve()
    database = root / "real.sqlite3"
    raw = root / "raw" / "bse"
    raw.mkdir(parents=True, exist_ok=True)
    for filename, _, payload, *_ in sessions.values():
        target = raw / filename
        aliases = [p for p in raw.iterdir() if p.name.casefold() == filename.casefold()]
        if any(p.read_bytes() != payload for p in aliases):
            raise ValueError(f"Conflicting raw file for {filename}")
    stamp = datetime.now(timezone.utc)
    if backup_first:
        backup = root / f"real.before-bse-{stamp.strftime('%Y%m%dT%H%M%S%fZ')}.sqlite3"
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(backup)) as copy:
            source.backup(copy)
        print(f"SQLite backup: {backup}")
    raw_names = {}
    for day, (name, _, payload, *_) in sessions.items():
        raw_names[day] = stage_daily(raw, name, payload).name

    results = []
    with Session(engine("real")) as session, session.begin():
        session.execute(text("BEGIN IMMEDIATE"))
        existing = {row.key: row for row in session.scalars(select(Listing).where(Listing.exchange == "BSE"))}
        protected = set(session.scalars(select(Member.listing_id).join(Source).where(
            Source.exchange == "BSE", Source.kind == "master")))
        for day, (_, checksum, _, accepted, rejected, abb) in sessions.items():
            signature = "observed-bse-v1:" + checksum
            previous = session.scalar(select(Source).where(Source.signature == signature))
            if previous:
                if abb is not None:
                    actual = session.get(Quote, (existing["500002"].id, day))
                    if not actual or Decimal(actual.close) != abb:
                        raise ValueError(f"Existing ABB quote did not verify for {day}")
                results.append((day, previous.accepted, len(rejected), 0, "already imported"))
                continue
            if strict_identity:
                conflicts = [r for r in accepted if r["key"] in existing and existing[r["key"]].isin
                             and identities[r["key"]] != {effective_id("BSE", r["key"], existing[r["key"]].isin, day)}]
                if len(conflicts) * 20 >= len(accepted):
                    raise ValueError("BSE ISIN mismatch on at least 5% of eligible rows. Check the master.")
                excluded = {r["key"] for r in conflicts}
                accepted = [r for r in accepted if r["key"] not in excluded]
                rejected = rejected + [dict(key=r["key"], row_number=r["row_number"],
                                            reason="BSE ISIN mismatch. Review corporate actions.") for r in conflicts]
            observed = Source(signature="snapshot:" + signature, exchange="BSE", kind="observed",
                              day=day, filename=raw_names[day], imported_at=stamp.isoformat())
            daily = Source(signature=signature, exchange="BSE", kind="daily", day=day,
                           filename=raw_names[day], imported_at=stamp.isoformat(), accepted=len(accepted))
            session.add_all((observed, daily))
            missing = []
            for row in accepted:
                key = row["key"]
                candidates = identities[key]
                stable = next(iter(candidates)) if len(candidates) == 1 else None
                if key not in existing:
                    listing = Listing(exchange="BSE", key=key, isin=stable)
                    existing[key] = listing
                    missing.append(listing)
                else:
                    listing = existing[key]
                    if strict_identity and stable == effective_id("BSE", key, listing.isin, day):
                        stable = listing.isin
                    if strict_identity and listing.isin and stable != listing.isin:
                        raise ValueError(f"BSE ISIN mismatch for {key}. Review the master and corporate actions.")
                    if listing.id not in protected:
                        if stable and not listing.isin:
                            listing.isin = stable
                        elif len(candidates) > 1 or (stable and listing.isin != stable):
                            listing.isin = None
            session.add_all(missing)
            session.flush()
            session.execute(insert(Member), [
                dict(source_id=observed.id, listing_id=existing[row["key"]].id,
                     company=row["company"], symbol=row["symbol"], segment="Unknown")
                for row in accepted
            ])
            coverage = session.get(Coverage, ("BSE", day))
            if not coverage:
                master = master_snapshot(session, "BSE", day)
                session.add(Coverage(exchange="BSE", day=day, master_id=(master or observed).id))
            previous_quotes = {row.listing_id: row for row in session.scalars(
                select(Quote).join(Listing).where(Listing.exchange == "BSE", Quote.day == day))}
            records = []
            for row in accepted:
                listing_id = existing[row["key"]].id
                values = {field: row[field] for field in ("open", "high", "low", "close", "volume")}
                if previous_row := previous_quotes.get(listing_id):
                    if any(Decimal(getattr(previous_row, field)) != Decimal(value) for field, value in values.items()):
                        raise ValueError(f"Conflicting stored price: BSE {row['key']} {day}")
                else:
                    records.append(dict(listing_id=listing_id, source_id=daily.id, day=day, **values))
            if records:
                session.execute(insert(Quote), records)
            if rejected:
                session.execute(insert(Rejection), [dict(source_id=daily.id, **row) for row in rejected])
            observed.accepted = len(accepted)
            results.append((day, len(accepted), len(rejected), len(records), "imported"))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    try:
        append_bundle(args.bundle)
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation, BadZipFile, csv.Error, sqlite3.Error) as error:
        parser.exit(1, f"BSE import stopped: {error}\n")


if __name__ == "__main__":
    main()
