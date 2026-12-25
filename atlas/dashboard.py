"""Read-only EOD analytics and source-file verification."""
import csv
import io
import os
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

import pandas as pd
from atlas.identifiers import as_of as effective_id
from sqlalchemy import and_, func, select, tuple_, text
from sqlalchemy.orm import aliased

from atlas.db import Coverage, Listing, Member, Quote, Source
from atlas.importer import csv_file, listing_snapshot

UDIFF = {"TradDt", "BizDt", "Src", "Sgmt", "FinInstrmTp", "ISIN", "TckrSymb",
         "FinInstrmId", "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol"}


@lru_cache(maxsize=12)
def read_udiff(path, mtime_ns, size):
    """Cache by file identity and metadata so new local downloads are picked up."""
    name, raw = csv_file(path, path.read_bytes())
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    if not reader.fieldnames or not UDIFF.issubset(reader.fieldnames):
        return None, []
    if len(reader.fieldnames) != len(set(reader.fieldnames)):
        return None, []
    records = []
    for raw_row in reader:
        if None in raw_row or any(value is None for value in raw_row.values()):
            return None, []
        records.append({key: value.strip() for key, value in raw_row.items()})
    return name, records


def raw_path(exchange):
    return Path(os.environ.get("ATLAS_DATA_DIR", "data")) / "raw" / exchange.lower()


def official_file(exchange, day, filename=None):
    if filename:
        filename = filename.split(" / ", 1)[0]
        if Path(filename).name != filename:
            return None, []
        paths = [raw_path(exchange) / filename]
    else:
        stem = f'BhavCopy_{exchange}_CM_0_0_0_{day.replace("-", "")}_F_0000.csv'
        paths = [raw_path(exchange) / (stem + suffix) for suffix in ("", ".zip")]
    valid = []
    for path in paths:
        try:
            stat = path.stat()
            name, rows = read_udiff(path, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError, csv.Error, BadZipFile, RuntimeError):
            continue
        if rows and all(row["Src"] == exchange and row["Sgmt"] == "CM"
                        and row["TradDt"] == row["BizDt"] == day for row in rows):
            valid.append((name, rows))
    return valid[0] if len(valid) == 1 else (None, [])


def quote_fields(row):
    try:
        prices = {key: Decimal(row[field]) for key, field in
                  zip(("open", "high", "low", "close"), ("OpnPric", "HghPric", "LwPric", "ClsPric"))}
        volume = int(row["TtlTradgVol"])
        if (not all(value.is_finite() and 0 < value < 10**15 for value in prices.values())
                or not 0 <= volume <= 2**63 - 1
                or not prices["low"] <= min(prices["open"], prices["close"])
                <= max(prices["open"], prices["close"]) <= prices["high"]):
            return None
    except (ValueError, InvalidOperation):
        return None
    return {**{key: format(value, "f") for key, value in prices.items()}, "volume": str(volume)}


def staged_peer(exchange, day, isin):
    if not isin:
        return None
    name, rows = official_file(exchange, day)
    matches = [row for row in rows if row["ISIN"] == isin and row["FinInstrmTp"] == "STK"]
    if len(matches) != 1:
        return None
    row = matches[0]
    quote = quote_fields(row)
    if not quote or not row["FinInstrmId"] or int(quote["volume"]) == 0:
        return None
    return {"exchange": exchange, "key": row["FinInstrmId"] if exchange == "BSE" else row["TckrSymb"],
            "isin": isin, "quote": {**quote, "file": name, "imported_at": None}}


def source_index(exchange, day, filename):
    name, rows = official_file(exchange, day, filename)
    if name != filename:
        return {}
    indexed = defaultdict(list)
    for row in rows:
        if row["FinInstrmTp"] == "STK":
            key = row["TckrSymb"] if exchange == "NSE" else row["FinInstrmId"]
            indexed[(key, None if exchange == "BSE" else row["ISIN"])].append(row)
    return indexed


def previous_close(rows, quote):
    matching = []
    for row in rows:
        parsed = quote_fields(row)
        if parsed and int(parsed["volume"]) == quote.volume and all(
            Decimal(parsed[field]) == Decimal(getattr(quote, field))
            for field in ("open", "high", "low", "close")
        ):
            matching.append(row)
    if len(matching) != 1:
        return None
    try:
        reference = Decimal(matching[0].get("PrvsClsgPric", ""))
        return float(reference) if reference.is_finite() and 0 < reference < 10**15 else None
    except InvalidOperation:
        return None


def eod_dashboard(session, dataset, day, exchange, q, sort, descending, page, size, classifications=None, sector=None, movers_per_side=5, latest_prices=False, group_isin=False, segment=None, movement=None, prioritize_exact=False, period_start=None, events=None):
    combined=hasattr(session.bind,"atlas_sources")
    if combined:
        latest_prices=False
    calendar = select(Coverage.day)
    if exchange:
        calendar = calendar.where(Coverage.exchange == exchange)
    days = session.scalars(calendar.distinct().order_by(Coverage.day.desc())).all()
    day = day or (days[0] if days else None)
    available = []
    master_ids = []
    observed_period = False
    for venue in ([exchange] if exchange else ["NSE", "BSE"]):
        coverage = session.get(Coverage, (venue, day)) if day else None
        if coverage:
            available.append(venue)
        if group_isin and not period_start:
            master = listing_snapshot(session, venue)
        else:
            master = session.get(Source, coverage.master_id) if coverage else listing_snapshot(session, venue, day)
        if master and master.kind == "observed" and period_start:
            observed_period = True
        elif master:
            master_ids.append(master.id)
    records, indices = [], {}
    demo_refs = {}
    if dataset == "demo" and day:
        prior = next((date for date in days if date < day), None)
        if prior:
            demo_refs = dict(session.execute(select(Quote.listing_id, Quote.close)
                                             .where(Quote.day == prior)).all())
    members = Member.source_id.in_(master_ids)
    if combined:
        # One current directory entry per listing, including previously observed BSE codes.
        members=tuple_(Member.listing_id,Member.source_id).in_(
            text("SELECT listing_id,source_id FROM directory"))
        if exchange:
            members=members & (Listing.exchange==exchange)
    elif observed_period:
        # Materialize the latest dated membership once, including out-of-order backfills.
        observed = (select(Member.listing_id, Member.source_id, func.row_number().over(
                        partition_by=Member.listing_id, order_by=(Source.day.desc(), Source.id.desc())).label("pos"))
                    .join(Source).where(Source.exchange == "BSE", Source.kind == "observed",
                                        Source.day.between(period_start, day)).subquery())
        members = members | tuple_(Member.listing_id, Member.source_id).in_(
            select(observed.c.listing_id, observed.c.source_id).where(observed.c.pos == 1))
    statement = (select(Listing, Member, Quote, Source.filename).select_from(Listing)
                 .join(Member, Member.listing_id == Listing.id)
                 .outerjoin(Quote, and_(Quote.listing_id == Listing.id, Quote.day == day))
                 .outerjoin(Source, Source.id == Quote.source_id)
                 .where(members))
    periods = {}
    if period_start and day:
        spans = (select(Quote.listing_id, func.min(Quote.day).label("first"),
                        func.max(Quote.day).label("last"), func.sum(Quote.volume).label("volume"),
                        func.min(Quote.source_id).label("lowest"),func.max(Quote.source_id).label("highest"),
                        func.count().label("sessions"))
                 .where(Quote.day.between(period_start, day)).group_by(Quote.listing_id).subquery())
        first_quote, last_quote = aliased(Quote), aliased(Quote)
        periods = {row.listing_id: row for row in session.execute(
            select(spans, first_quote.close.label("start_close"), last_quote.close.label("end_close"))
            .join(first_quote, and_(first_quote.listing_id == spans.c.listing_id, first_quote.day == spans.c.first))
            .join(last_quote, and_(last_quote.listing_id == spans.c.listing_id, last_quote.day == spans.c.last)))}
    previous={}
    if combined and not period_start:
        for ex,calendar_map in session.bind.atlas_previous.items():
            if day in calendar_map:
                for ident,sid,close,vol in session.execute(select(Quote.listing_id,Quote.source_id,Quote.close,Quote.volume)
                        .join(Listing).where(Listing.exchange==ex,Quote.day==calendar_map[day])):
                    if vol and sid<0:
                        previous[ident,sid]=float(close)
    sectors = set()
    for listing, member, quote, source in session.execute(statement):
        category = (classifications or {}).get((listing.exchange, listing.key), {}).get("sector")
        if category:
            sectors.add(category)
        if sector and category != sector:
            continue
        reference = None
        if quote and quote.volume and not period_start:
            if combined and quote.source_id<0:
                reference=previous.get((listing.id,quote.source_id))
            elif dataset == "real":
                source_key = (listing.exchange, day, source)
                if source_key not in indices:
                    indices[source_key] = source_index(*source_key)
                reference = previous_close(indices[source_key].get((listing.key, None if listing.exchange == "BSE" else effective_id(listing.exchange, listing.key, listing.isin, quote.day)), []), quote)
            elif listing.id in demo_refs:
                reference = float(demo_refs[listing.id])
        change = (float(Decimal(quote.close) - Decimal(str(reference))) / reference * 100
                  if quote and reference else None)
        records.append({"sector": category, "id": listing.id, "company": member.company, "symbol": member.symbol,
                        "key": listing.key, "isin": listing.isin, "exchange": listing.exchange,
                        "segment": member.segment, "quote_day": quote.day if quote else None, "close": float(quote.close) if quote else None,
                        "change": change, "volume": str(quote.volume) if quote else None,
                        "status": ("no_trade" if not quote.volume else "matched") if quote else
                                  ("missing" if listing.exchange in available else "not_imported")})
        if combined:
            records[-1].update(origin=session.bind.atlas_sources.get(quote.source_id,"Official") if quote else "Missing",
                open=float(quote.open) if quote else None,high=float(quote.high) if quote else None,
                low=float(quote.low) if quote else None)
        if period_start and (span := periods.get(listing.id)):
            from atlas.actions import linked, factor
            notices = linked(events or {}, listing)
            first = Decimal(span.start_close) / factor(notices, span.first)
            last = Decimal(span.end_close) / factor(notices, span.last)
            volume = span.volume
            if factor(notices, span.first) != 1:
                volume = sum(v * factor(notices, d) for d, v in session.execute(
                    select(Quote.day, Quote.volume).where(Quote.listing_id == listing.id,
                                                         Quote.day.between(span.first, span.last))))
            change = (last / first - 1) * 100 if span.first != span.last else None
            records[-1].update(quote_day=span.last, close=float(last),
                               change=float(change) if change is not None else None,
                               volume=str(volume), status="matched")
            if combined:
                origin=session.bind.atlas_sources.get(span.lowest,"Official")
                if span.lowest<0 and span.highest!=span.lowest:
                    origin="Mixed · "+origin
                records[-1].update(origin=origin,first_day=span.first,sessions=span.sessions)
                if span.first!=period_start:
                    records[-1].update(change=None,origin=origin+" · late start")
                if span.last!=day:
                    records[-1].update(status="older_quote",change=None)
    columns = ["quote_day", "sector", "id", "company", "symbol", "key", "isin", "exchange", "segment", "close", "change", "volume", "status"]
    if combined:
        columns+=["origin","open","high","low"]
        if period_start:
            columns+=["first_day","sessions"]
    frame = pd.DataFrame.from_records(records, columns=columns)
    comparable = frame.loc[frame["change"].notna()].copy()
    changes = comparable["change"]
    ranked = comparable.sort_values(["change", "symbol", "exchange"], ascending=[False, True, True])
    gainers = ranked[ranked["change"] > 0].head(movers_per_side)
    losers = ranked[ranked["change"] < 0].tail(movers_per_side).iloc[::-1]
    metrics = {"listings": len(frame), "matched": int(frame["close"].notna().sum()),
               "compared": len(comparable), "up": int((changes > 0).sum()),
               "down": int((changes < 0).sum()), "flat": int((changes == 0).sum()),
               "volume": str(sum(int(record["volume"]) for record in records if record["volume"] is not None))}
    if combined:
        metrics["sources"]={ex:session.bind.atlas_counts[ex].get(day,{}) for ex in ([exchange] if exchange else ["NSE","BSE"])}
    if segment:
        frame = frame[frame["segment"] == segment]
    if movement == "gainers":
        frame = frame[frame["change"] > 0]
    elif movement == "losers":
        frame = frame[frame["change"] < 0]
    elif movement == "flat":
        frame = frame[frame["change"] == 0]
    if group_isin:
        frame["security"] = frame["isin"].fillna("listing:" + frame["id"].astype(str))
    search = q.strip().casefold()
    if search:
        matches = frame[["company", "symbol", "isin", "key"]].apply(
            lambda col: col.astype("string").str.casefold().str.contains(search, regex=False, na=False))
        matching_rows = matches.any(axis=1)
        if group_isin:
            matching_rows = frame["security"].isin(frame.loc[matching_rows, "security"])
        frame = frame[matching_rows]
    if latest_prices and day and any(date < day for date in days):

        frame = frame.copy()
        missing = frame[frame["close"].isna()]
        if not missing.empty:
            older = aliased(Quote)
            latest = (select(func.max(older.day)).where(older.listing_id == Quote.listing_id,
                                                       older.day < day).correlate(Quote).scalar_subquery())
            previous = {quote.listing_id: (quote, filename) for quote, filename in session.execute(
                select(Quote, Source.filename).join(Source)
                .where(Quote.listing_id.in_(missing["id"].tolist()), Quote.day == latest))}
            for index, item in missing.iterrows():
                match = previous.get(item["id"])
                if not match:
                    continue
                quote, filename = match
                reference = None
                if quote.volume and dataset == "real":
                    source_key = (item["exchange"], quote.day, filename)
                    if source_key not in indices:
                        indices[source_key] = source_index(*source_key)
                    reference = previous_close(indices[source_key].get((item["key"], None if item["exchange"] == "BSE" else item["isin"]), []), quote)
                elif quote.volume:
                    older_close = session.scalar(select(Quote.close).where(
                        Quote.listing_id == item["id"], Quote.day < quote.day).order_by(Quote.day.desc()).limit(1))
                    reference = float(older_close) if older_close else None
                frame.loc[index, ["close", "volume", "quote_day", "status", "change"]] = [
                    float(quote.close), str(quote.volume), quote.day, "older_quote",
                    (float(quote.close) / reference - 1) * 100 if reference else None,
                ]
    if sort == "abs_change":
        frame = frame.assign(order_key=pd.to_numeric(frame["change"]).abs())
        frame = frame.sort_values(["order_key", "id"], ascending=[not descending, True], na_position="last")
    elif sort == "volume":
        sort_values = frame["volume"].map(lambda value: int(value) if value is not None else 0)
        frame = frame.assign(order_key=sort_values, missing_volume=frame["volume"].isna())
        frame = frame.sort_values(["missing_volume", "order_key", "id"], ascending=[True, not descending, True])
    else:
        frame = frame.sort_values([sort, "id"], ascending=[not descending, True], na_position="last")

    if search and prioritize_exact:
        exact = frame[["company", "symbol", "isin", "key"]].apply(
            lambda col: col.astype("string").str.casefold().eq(search).fillna(False)).any(axis=1)
        if group_isin:
            exact = frame["security"].isin(frame.loc[exact, "security"])
        frame = frame.assign(exact_match=exact).sort_values("exact_match", ascending=False, kind="stable")

    def entries(data):
        return data[columns].astype(object).where(pd.notna(data[columns]), None).to_dict("records")

    start, end = (page - 1) * size, page * size
    group_total = len(frame)
    if group_isin:
        groups = frame["security"].drop_duplicates().tolist()
        group_total = len(groups)
        page_order = {key: rank for rank, key in enumerate(groups[start:end])}
        selected = frame[frame["security"].isin(page_order)]
        items = entries(selected.assign(group_order=selected["security"].map(page_order))
                        .sort_values("group_order", kind="stable"))
    else:
        items = entries(frame.iloc[start:end])
    tape={}
    if combined and exchange and not period_start:
        current=frame[frame["close"].notna()]
        pinned=current[current["symbol"].isin(["RELIANCE","TCS","HDFCBANK","INFY","ICICIBANK"])]
        tape["tape"]=entries(pinned if not pinned.empty else current.head(5))
    return {**tape,"sectors": sorted(sectors), "days": days, "day": day, "exchanges_with_imports": available,
            "metrics": metrics, "gainers": entries(gainers), "losers": entries(losers),
            "total": len(frame), "group_total": group_total, "items": items}
