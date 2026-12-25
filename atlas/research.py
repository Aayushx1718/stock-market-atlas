"""Local research calculations. Intraday timestamps denote completed bars."""
import csv
import os
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from atlas.unified import view_engine, label
from fastapi import Request, APIRouter, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas.dashboard import eod_dashboard, previous_close, source_index
from atlas.market_calendar import month_before, read_calendar, schedule_days, scheduled_session
from atlas.db import Coverage, IntradayBar, Listing, Member, Quote, Source, engine

router = APIRouter(prefix="/api/research")
Dataset = Literal["demo", "real"]


def auxiliary(dataset, name):
    root = (Path(__file__).resolve().parents[1] / "fixtures" / "demo" if dataset == "demo"
            else Path(os.environ.get("ATLAS_DATA_DIR", "data")) / "research")
    path = root / name
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


from atlas import actions
from atlas.identifiers import as_of as effective_id


def history(session, listing_id, through=None, since=None):
    statement = select(Quote).where(Quote.listing_id == listing_id)
    if since:
        statement = statement.where(Quote.day >= since.isoformat())
    if through:
        statement = statement.where(Quote.day <= through)
    return [{"day": row.day, "open": float(row.open), "high": float(row.high),
             "low": float(row.low), "close": float(row.close), "volume": row.volume, "origin":label(session,row.source_id)}
            for row in session.scalars(statement.order_by(Quote.day))]


def index_series(dataset):
    values = {}
    try:
        for row in auxiliary(dataset, "nifty.csv"):
            day = date.fromisoformat(row["date"]).isoformat()
            close = float(row["close"])
            if not 0 < close < float("inf") or day in values:
                raise ValueError
            values[day] = close
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(422, "Invalid Nifty close file") from error
    return values


@router.get("/history/{listing_id}")
def stock_history(listing_id: int, dataset: Dataset = "demo", through: date | None = None, popup: bool = False, since: date | None = None, adjusted: bool = False, request: Request = None):
    with Session(view_engine(request,dataset)) as session:
        listing = session.get(Listing, listing_id)
        if not listing:
            raise HTTPException(404, "Listing not found")
        category = classifications(dataset).get((listing.exchange, listing.key), {})
        dates = session.scalars(select(Coverage.day).distinct().order_by(Coverage.day.desc())).all()
        end = through or (date.fromisoformat(dates[0]) if dates else None)
        if since and (not end or since > end or since.year < 1900 or end.year > date.today().year + 1):
            raise HTTPException(422, "Invalid history range")
        bars = history(session, listing_id, end.isoformat() if end else None, since)
        if adjusted and dataset == "real" and end:
            actions.adjust(bars, actions.linked(actions.index(end), listing))
        start = since or month_before(end) if end else None
        month = [bar for bar in bars if start and start.isoformat() <= bar["day"]]
        observed = {bar["day"] for bar in month}
        expected = set()
        if start and dataset == "real":
            calendars = {year: read_calendar(listing.exchange, year) for year in range(start.year, end.year + 1)}
            expected = {day.isoformat() for day in schedule_days(start, end)
                        if scheduled_session(day, calendars[day.year])}
        reference = None
        if popup and dataset == "real" and end:
            quote = session.get(Quote, (listing_id, end.isoformat()))
            if quote and quote.source_id>0:
                source = session.get(Source, quote.source_id)
                rows = source_index(listing.exchange, quote.day, source.filename)
                reference = previous_close(rows.get((listing.key, effective_id(listing.exchange, listing.key, listing.isin, quote.day)), []), quote)
        return {"bars": bars, "previous_close": reference, "days": dates, "through": end, "month_start": start,
                "month": month, "missing_sessions": sorted(expected - observed), "sector": category.get("sector"),
                "nifty50": category.get("nifty50") == "1" if category else None}


@router.get("/session-coverage")
def session_coverage(dataset: Dataset = "real", through: date | None = None):
    with Session(engine(dataset)) as session:
        daily = {(exchange, day): count for exchange, day, count in session.execute(
            select(Listing.exchange, Quote.day, func.count()).join(Quote).group_by(Listing.exchange, Quote.day))}
    intraday_counts = defaultdict(set)
    if dataset == "real":
        for row in auxiliary("real", "intraday.csv"):
            intraday_counts[row["exchange"], row["timestamp"][:10]].add(row["key"])
        with Session(engine("real")) as session:
            for venue, day, key in session.execute(select(Listing.exchange, IntradayBar.day, Listing.key)
                    .join(IntradayBar).distinct()):
                intraday_counts[venue, day].add(key)
    else:
        for bar in intraday(dataset):
            intraday_counts[bar["exchange"], bar["day"]].add(bar["key"])
    present = set(daily) | set(intraday_counts)
    end = through or max((date.fromisoformat(day) for _, day in present), default=None)
    if end is None:
        return {"through": None, "rows": []}
    start = month_before(end)
    rows = []
    for exchange in ("NSE", "BSE"):
        calendars = {year: read_calendar(exchange, year) if dataset == "real" else None
                     for year in range(start.year, end.year + 1)}
        for day in schedule_days(start, end):
            stamp = day.isoformat()
            key = exchange, stamp
            scheduled = scheduled_session(day, calendars[day.year])
            if key in present or (dataset == "real" and scheduled != ()):
                rows.append({"exchange": exchange, "day": stamp, "scheduled": "Unknown" if scheduled is None
                             else "Trading session" if scheduled else "Closed",
                             "daily_quotes": daily.get(key, 0), "intraday_listings": len(intraday_counts[key])})
    return {"through": end, "rows": sorted(rows, key=lambda row: (row["day"], row["exchange"]), reverse=True)}


def classifications(dataset):
    try:
        metadata = {}
        for row in auxiliary(dataset, "classification.csv"):
            key = (row["exchange"], row["key"])
            if key in metadata or key[0] not in ("NSE", "BSE") or not key[1] or row["nifty50"] not in ("0", "1"):
                raise ValueError
            metadata[key] = row
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(422, "Invalid classification file") from error
    return metadata


def relative(value, benchmark):
    return (value - benchmark) * 100 if value is not None and benchmark is not None else None


def sector_index_returns(dataset, start, end):
    series = defaultdict(dict)
    try:
        for row in auxiliary(dataset, "sector_indices.csv"):
            name, day = row["name"].strip(), date.fromisoformat(row["date"]).isoformat()
            close = float(row["close"])
            if not name or not 0 < close < float("inf") or day in series[name]:
                raise ValueError
            series[name][day] = close
    except (AttributeError, KeyError, ValueError, TypeError) as error:
        raise HTTPException(422, "Invalid sector index close file") from error
    return [{"name": name, "return": points[end] / points[start] - 1 if start in points and end in points else None}
            for name, points in sorted(series.items())]


@router.get("/overview")
def overview(dataset: Dataset = "demo", nifty_only: bool = False):
    metadata = classifications(dataset)
    with Session(engine(dataset)) as session:
        dates = session.scalars(select(Quote.day).distinct().order_by(Quote.day.desc()).limit(2)).all()
        if len(dates) < 2:
            return {"dates": dates, "movers": [], "sectors": [], "sector_indices": [], "breadth": None, "benchmark": None,
                    "classification": bool(metadata)}
        latest, previous = dates
        quotes = defaultdict(dict)
        for quote, listing in session.execute(select(Quote, Listing).join(Listing).where(Quote.day.in_(dates))):
            quotes[listing.id][quote.day] = (quote, listing)
        movers = []
        for listing_id, records in quotes.items():
            if latest not in records or previous not in records:
                continue
            end, listing = records[latest]
            start, _ = records[previous]
            category = metadata.get((listing.exchange, listing.key), {})
            if not start.volume or not end.volume or (nifty_only and category.get("nifty50") != "1"):
                continue
            member = session.scalar(select(Member).join(Source).where(Member.listing_id == listing_id)
                                    .order_by(Source.day.desc(), Source.id.desc()).limit(1))
            movers.append({"id": listing_id, "symbol": member.symbol, "exchange": listing.exchange,
                           "isin": listing.isin, "sector": category.get("sector"),
                           "return": float(end.close) / float(start.close) - 1})
    benchmark = index_series(dataset)
    benchmark_return = benchmark[latest] / benchmark[previous] - 1 if all(d in benchmark for d in dates) else None
    baskets = defaultdict(list)
    seen = set()
    for item in sorted(movers, key=lambda row: row["exchange"] != "NSE"):
        identity = item["isin"] or item["id"]
        if item["sector"] and identity not in seen:
            baskets[item["sector"]].append(item["return"])
            seen.add(identity)
    return {"dates": dates, "movers": sorted(movers, key=lambda item: item["return"], reverse=True),
            "benchmark": benchmark_return, "classification": bool(metadata),
            "sector_indices": [{**item, "relative": relative(item["return"], benchmark_return)}
                               for item in sector_index_returns(dataset, previous, latest)],
            "breadth": {"up": sum(item["return"] > 0 for item in movers),
                        "down": sum(item["return"] < 0 for item in movers),
                        "flat": sum(item["return"] == 0 for item in movers)},
            "sectors": [{"name": name, "return": sum(items) / len(items), "relative": relative(sum(items) / len(items), benchmark_return), "count": len(items)}
                        for name, items in sorted(baskets.items())]}


def intraday(dataset, day=None):
    rows = []
    seen = set()
    try:
        for raw in auxiliary(dataset, "intraday.csv"):
            instant = datetime.fromisoformat(raw["timestamp"])
            if instant.utcoffset() is None or instant.utcoffset().total_seconds() != 19800:
                raise ValueError
            prices = {field: float(raw[field]) for field in ("open", "high", "low", "close")}
            volume = int(raw["volume"])
            identity = (instant, raw["exchange"], raw["key"])
            if (identity in seen or raw["exchange"] not in ("NSE", "BSE") or not raw["key"]
                    or not all(0 < value < float("inf") for value in prices.values()) or volume < 0
                    or not prices["low"] <= min(prices["open"], prices["close"])
                    <= max(prices["open"], prices["close"]) <= prices["high"]):
                raise ValueError
            seen.add(identity)
            rows.append({**prices, "timestamp": instant.isoformat(), "day": instant.date().isoformat(),
                         "volume": volume, "exchange": raw["exchange"], "key": raw["key"]})
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(422, "Invalid intraday file: check unique keys, OHLCV and timestamps in IST") from error
    if dataset == "real":
        with Session(engine(dataset)) as session:
            listed = set(session.execute(select(Listing.exchange, Listing.key)).tuples())
            if any((row["exchange"], row["key"]) not in listed for row in rows):
                raise HTTPException(422, "Intraday listing absent from the imported equity masters")
            query = select(IntradayBar, Listing).join(Listing)
            if day:
                query = query.where(IntradayBar.day == day)
            saved = {(listing.exchange, listing.key, bar.timestamp): {
                "exchange": listing.exchange, "key": listing.key, "timestamp": bar.timestamp,
                "day": bar.day, "interval": bar.interval, "volume": bar.volume,
                **{field: float(getattr(bar, field)) for field in ("open", "high", "low", "close")},
            } for bar, listing in session.execute(query)}
        rows = [row for row in rows if (not day or row["day"] == day)
                and (row["exchange"], row["key"], row["timestamp"]) not in saved]
        rows.extend(saved.values())
    return sorted(rows, key=lambda row: row["timestamp"])


def imported_intraday_days():
    legacy = {row.get("timestamp", "")[:10] for row in auxiliary("real", "intraday.csv")}
    with Session(engine("real")) as session:
        saved = set(session.scalars(select(IntradayBar.day).distinct()))
    return sorted((legacy - {""}) | saved, reverse=True)


def official_references(session, day):
    indices = {}
    references = {}
    statement = (select(Listing, Quote, Source.filename).select_from(Listing)
                 .join(Quote, Quote.listing_id == Listing.id).join(Source, Source.id == Quote.source_id))
    for listing, quote, filename in session.execute(statement.where(Quote.day == day)):
        index_key = (listing.exchange, filename)
        if index_key not in indices:
            indices[index_key] = source_index(listing.exchange, day, filename)
        references[listing.id] = previous_close(indices[index_key].get((listing.key, listing.isin), []), quote)
    return references


def replay_trace(bars, baseline, include_price=False):
    if not baseline:
        return []
    points = []
    previous = None
    for bar in bars:
        timestamp = datetime.fromisoformat(bar["timestamp"])
        point = {"timestamp": bar["timestamp"], "value": (bar["close"] / baseline - 1) * 100}
        if include_price:
            point["price"] = bar["close"]
        if previous and bar.get("interval") and timestamp - previous > timedelta(minutes=bar["interval"]):
            point["gap"] = True
        points.append(point)
        previous = timestamp
    return points


def session_clock(rows, day, step):
    day_rows = [row for row in rows if row["day"] == day]
    times = sorted({row["timestamp"] for row in day_rows})
    if not times:
        return [], times, None
    clock = times[min(step, len(times) - 1)]
    return [row for row in day_rows if row["timestamp"] <= clock], times, clock


def replay_frame(rows, day, step, symbol=None):
    day_rows, times, clock = session_clock(rows, day, step)
    if not clock:
        return {"clock": None, "steps": 0, "bars": [], "rankings": [], "breadth": None}
    visible = defaultdict(list)
    for row in day_rows:
        visible[f'{row["exchange"]}:{row["key"]}'].append(row)
    rankings = sorted([{"symbol": key, "return": bars[-1]["close"] / bars[0]["open"] - 1}
                       for key, bars in visible.items() if any(bar["volume"] for bar in bars)],
                      key=lambda row: row["return"], reverse=True)
    return {"clock": clock, "steps": len(times), "symbols": sorted(visible),
            "bars": visible.get(symbol or next(iter(visible), ""), []), "rankings": rankings,
            "breadth": {"up": sum(row["return"] > 0 for row in rankings),
                        "down": sum(row["return"] < 0 for row in rankings),
                        "flat": sum(row["return"] == 0 for row in rankings)}}


@router.get("/replay")
def replay(dataset: Dataset = "demo", day: str | None = None,
           step: Annotated[int, Query(ge=0)] = 0, symbol: str | None = None):
    rows = intraday(dataset)
    days = sorted({row["day"] for row in rows})
    return {"days": days, **replay_frame(rows, day or (days[-1] if days else None), step, symbol)}


def benchmark_trace(day, clock, visible_times):
    """Use only supplied intraday benchmark closes matched to equity timestamps."""
    points = {}
    try:
        for row in auxiliary("demo", "intraday_nifty.csv"):
            instant = datetime.fromisoformat(row["timestamp"])
            stamp = instant.isoformat()
            close = float(row["close"])
            if instant.utcoffset() is None or instant.utcoffset().total_seconds() != 19800:
                raise ValueError
            if not 0 < close < float("inf") or stamp in points:
                raise ValueError
            points[stamp] = close
    except (KeyError, ValueError, TypeError) as error:
        raise HTTPException(422, "Invalid intraday Nifty fixture") from error
    matched = [stamp for stamp in visible_times if stamp in points and stamp[:10] == day and stamp <= clock]
    if not matched or matched[0] != visible_times[0]:
        return []
    base = points[matched[0]]
    return [{"timestamp": stamp, "value": (points[stamp] / base - 1) * 100} for stamp in matched]


def select_movers(rows, per_side=5):
    ranked = sorted((item for item in rows if item["change"] is not None),
                    key=lambda item: (-item["change"], item["symbol"], item["exchange"]))
    positive = [item for item in ranked if item["change"] > 0]
    negative = [item for item in ranked if item["change"] < 0]
    selected = positive[:per_side] + negative[-per_side:]
    selected_ids = {item["id"] for item in selected}
    for item in sorted(ranked, key=lambda item: -abs(item["change"])):
        if len(selected) >= 2 * per_side:
            break
        if item["id"] not in selected_ids:
            selected.append(item)
    return sorted(selected, key=lambda item: (-item["change"], item["symbol"], item["exchange"]))


def daily_close_trends(session, day, movers, focus, start=None, events=None):
    if not day:
        return {}, None, None
    end = date.fromisoformat(day)
    start = start or month_before(end).isoformat()
    listing_ids = {stock["id"] for stock in movers}
    if focus is not None:
        listing_ids.add(focus)
    previous_days = defaultdict(set)
    for exchange, stamp in session.execute(select(Coverage.exchange, Coverage.day)
                                           .where(Coverage.day.between(start, day))):
        previous_days[exchange].add(stamp)
    from bisect import bisect_right
    begin = date.fromisoformat(start)
    for venue, stamps in previous_days.items():
        calendars = {y: read_calendar(venue, y) for y in range(begin.year, end.year + 1)}
        stamps.update(d.isoformat() for d in schedule_days(begin, end) if scheduled_session(d, calendars[d.year]))
        previous_days[venue] = sorted(stamps)
    observations = defaultdict(list)
    query = (select(Quote, Listing.exchange).join(Listing, Listing.id == Quote.listing_id)
             .where(Quote.listing_id.in_(listing_ids), Quote.day.between(start, day)).order_by(Quote.day))
    for quote, exchange in session.execute(query):
        observations[quote.listing_id].append((quote, exchange))
    traces = {}
    for listing_id, quotes in observations.items():
        notices = actions.linked(events, session.get(Listing, listing_id)) if events else ()
        baseline = float(quotes[0][0].close) / float(actions.factor(notices, quotes[0][0].day))
        points = []
        prior = None
        for quote, venue in quotes:
            close = float(quote.close) / float(actions.factor(notices, quote.day))
            gap = bool(prior and bisect_right(previous_days[venue], prior) < bisect_right(previous_days[venue], quote.day) - 1)
            points.append({"timestamp": quote.day, "value": (close / baseline - 1) * 100, "price": close, "gap": gap, "origin":label(session,quote.source_id)})
            prior = quote.day
        traces[listing_id] = points
    return traces, min((stamp for stamps in previous_days.values() for stamp in stamps), default=day), day


@router.get("/waterfall")
def waterfall(dataset: Dataset = "real", day: date | None = None, sector: str = "",
              exchange: Literal["NSE", "BSE"] | None = None,
              step: Annotated[int | None, Query(ge=0)] = None,
              focus: int | None = None,
              density: Literal["compact", "expanded"] = "compact",
              q: str = "", sort: Literal["company", "symbol", "exchange", "segment", "close", "change", "abs_change", "volume"] = "company",
              descending: bool = False,
              page: Annotated[int, Query(ge=1)] = 1, intraday_only: bool = False,
              window: Literal["full", "0930"] = "0930", paged: bool = False,
              size: Annotated[int, Query(ge=1, le=100)] = 50,
              segment: Literal["Mainboard", "SME"] | None = None,
              movement: Literal["gainers", "losers", "flat"] | None = None,
              adjusted: bool = True, daily_view: Literal["period", "single"] | None = None, table: bool = False, since: date | None = None, request: Request = None):
    per_side = 12 if density == "expanded" else 5
    day_text = day.isoformat() if day else None
    metadata = classifications(dataset)
    if dataset == "real" and not intraday_only:
        with Session(view_engine(request,dataset)) as session:
            period_start = None
            if daily_view == "period":
                if day and since and since > day:
                    raise HTTPException(422, "From must precede To")
                bounds = select(func.min(Coverage.day), func.max(Coverage.day))
                if exchange:
                    bounds = bounds.where(Coverage.exchange == exchange)
                if since:
                    bounds = bounds.where(Coverage.day >= since.isoformat())
                if day:
                    bounds = bounds.where(Coverage.day <= day_text)
                period_start, day_text = session.execute(bounds).one()
                if not period_start and (since or day):
                    raise HTTPException(404, "No imported sessions in this range")
            events = actions.index(day_text) if adjusted and dataset == 'real' and day_text else {}
            data = eod_dashboard(session, dataset, day_text, exchange, q, sort, descending, page, size if paged else 12,
                                 classifications=metadata, sector=sector, movers_per_side=per_side,
                                 group_isin=paged, segment=segment, movement=movement, prioritize_exact=paged,
                                 period_start=period_start, events=events)
            movers = data["items"] if paged else data["gainers"] + data["losers"]
            priced = [item for item in movers if item["close"] is not None]
            start = data["day"] if daily_view == "single" else period_start
            traces, first, last = ({}, None, None) if table else daily_close_trends(
                session, data["day"], priced, focus, start, events)
            if period_start:
                first, last = period_start, day_text
            axis_days = sorted(session.scalars(
                select(Coverage.day).distinct().where(
                    Coverage.day.between(first, last), *((Coverage.exchange == exchange,) if exchange else ())
                ))) if first and last else []
        return {**data, "clock": None, "steps": 0, "step": None, "benchmark": [],
                "movers": [dict(item, trace=traces.get(item["id"], [])) for item in movers],
                "focus_trace": traces.get(focus, []), "detail": None, "start_time": first, "end_time": last,
                "axis_days": axis_days}

    if dataset == "real":
        days = imported_intraday_days()
        day_text = day_text or (days[0] if days else None)
        rows = intraday(dataset, day_text) if day_text else []
        if exchange:
            rows = [row for row in rows if row["exchange"] == exchange]
    else:
        rows = intraday(dataset)
        days = sorted({row["day"] for row in rows}, reverse=True)
        day_text = day_text or (days[0] if days else None)
    window_start = "09:30" if window == "0930" else "09:15"
    if dataset == "real" and window == "0930":
        windows = {ex: scheduled_session(date.fromisoformat(day_text),
                   read_calendar(ex, int(day_text[:4]))) for ex in ("NSE","BSE")} if day_text else {}
        rows = [r for r in rows if r["timestamp"][11:16] > window_start or
                (windows.get(r["exchange"]) and windows[r["exchange"]][1].isoformat() != "09:15:00")]
    visible, times, clock = session_clock(rows, day_text, step if step is not None else len(rows))
    grouped = defaultdict(list)
    for row in visible:
        grouped[(row["exchange"], row["key"])].append(row)
    sectors = sorted({row["sector"] for row in metadata.values() if row["sector"]})
    stocks, bars_by_id = [], {}
    with Session(engine(dataset)) as session:
        references = official_references(session, day_text) if dataset == "real" and visible else {}
        if dataset == "real" and visible:
            latest = select(Quote.listing_id, func.max(Quote.day).label("last")).where(
                Quote.day < day_text).group_by(Quote.listing_id).subquery()
            for lid, price in session.execute(select(Quote.listing_id, Quote.close).join(latest,
                    (latest.c.listing_id == Quote.listing_id) & (latest.c.last == Quote.day))):
                references.setdefault(lid, float(price))
        latest_member = (select(Member.source_id).join(Source).where(Member.listing_id == Listing.id,
            Source.day <= (day_text or "")).order_by(Source.day.desc(), Source.id.desc()).limit(1).correlate(Listing))
        members = session.execute(select(Listing, Member).join(Member).where(
            Member.source_id == latest_member.scalar_subquery())) if day_text else []
        seen = set()
        for listing, member in members:
            if listing.id in seen:
                continue
            seen.add(listing.id)
            venue_key = (listing.exchange, listing.key)
            category = metadata.get(venue_key, {}).get("sector")
            if (exchange and listing.exchange != exchange) or (sector and category != sector):
                continue
            bars = grouped[venue_key]
            baseline = references.get(listing.id) if dataset == "real" else (bars[0]["open"] if bars else None)
            trace = replay_trace(bars, baseline, include_price=dataset == "real") if any(bar["volume"] for bar in bars) else []
            bars_by_id[listing.id] = bars
            stocks.append({"id": listing.id, "key": listing.key, "symbol": member.symbol,
                           "company": member.company, "exchange": listing.exchange, "isin": listing.isin,
                           "segment": member.segment, "sector": category, "trace": trace,
                           **({"window_stats": {"start_price": bars[0]["close"], "start_time": bars[0]["timestamp"],
                                                "high": max(bar["high"] for bar in bars),
                                                "low": min(bar["low"] for bar in bars),
                                                "last_time": bars[-1]["timestamp"]}} if bars and dataset == "real" else {}),
                           "close": bars[-1]["close"] if bars else None,
                           "change": trace[-1]["value"] if trace else None,
                           "volume": str(sum(bar["volume"] for bar in bars)) if bars else None,
                           "status": "matched" if bars else "not_imported"})
    movers = select_movers(stocks, per_side)
    detail = next((dict(stock, bars=bars_by_id[stock["id"]]) for stock in stocks if stock["id"] == focus), None)
    search = q.casefold().strip()
    fields = ("company", "symbol", "isin", "key")

    def security(stock):
        return stock["isin"] or stock["id"]

    if dataset == "real" and paged:
        if segment:
            stocks = [stock for stock in stocks if stock["segment"] == segment]
        if movement:
            eligible = {"gainers": lambda value: value > 0, "losers": lambda value: value < 0,
                        "flat": lambda value: value == 0}[movement]
            stocks = [stock for stock in stocks if stock["change"] is not None and eligible(stock["change"])]
        matches = {security(stock) for stock in stocks
                   if any(search in (stock[field] or "").casefold() for field in fields)} if search else None
        if matches is not None:
            stocks = [stock for stock in stocks if security(stock) in matches]
    else:
        stocks = [stock for stock in stocks if any(search in (stock[field] or "").casefold() for field in fields)]

    sort_key = "change" if sort == "abs_change" else sort

    def rank_value(stock):
        value = stock[sort_key]
        if sort == "volume":
            return int(value)
        if sort == "abs_change":
            return abs(value)
        return value

    present = [stock for stock in stocks if stock[sort_key] is not None]
    absent = [stock for stock in stocks if stock[sort_key] is None]
    present.sort(key=rank_value, reverse=descending)
    stocks = present + absent
    group_total = len(stocks)
    items = stocks[(page - 1) * 12:page * 12]
    if dataset == "real" and paged:
        if search:
            exact = {security(stock) for stock in stocks
                     if any(search == (stock[field] or "").casefold() for field in fields)}
            stocks.sort(key=lambda stock: security(stock) not in exact)
        ranked = defaultdict(list)
        for stock in stocks:
            ranked[security(stock)].append(stock)
        group_total = len(ranked)
        items = [stock for group in list(ranked.values())[(page - 1) * size:page * size] for stock in group]
        movers = items
    visible_times = [stamp for stamp in times if clock and stamp <= clock]
    symbols_with_bars = sum(bool(bars) for bars in bars_by_id.values())
    return {"day": day_text, "stocks_with_bars": symbols_with_bars, "days": days, "clock": clock, "steps": len(times),
            "step": len(visible_times) - 1 if times else None, "sectors": sectors, "movers": movers,
            "benchmark": benchmark_trace(day_text, clock, visible_times) if clock and dataset == "demo" else [],
            "detail": detail, "total": len(stocks), "group_total": group_total, "items": items,
            "start_time": (f"{day_text}T{window_start}:00+05:30" if dataset == "real" else times[0]) if times else None,
            "end_time": (max(times[-1], f"{day_text}T15:30:00+05:30") if dataset == "real" else times[-1]) if times else None}


def swing(bars, benchmark, capital, risk, stop_pct, cost_bps, slip_bps):
    cash = capital
    position = pending = None
    trades, curve = [], []
    peak = capital
    drawdown = 0.0
    cost, slip = cost_bps / 10000, slip_bps / 10000
    for index, bar in enumerate(bars):
        if pending and position is None and bar["volume"]:
            entry = bar["open"] * (1 + slip)
            stop = entry * (1 - stop_pct)
            quantity = min(int(cash * risk / (entry - stop)), int(cash / (entry * (1 + cost))))
            if quantity:
                spent = quantity * entry * (1 + cost)
                cash -= spent
                position = {"signal": pending, "entry_day": bar["day"], "entry": entry,
                            "quantity": quantity, "stop": stop, "spent": spent}
        pending = None
        if position and bar["volume"] and bar["low"] <= position["stop"]:
            exit_price = min(bar["open"], position["stop"]) * (1 - slip)
            proceeds = exit_price * position["quantity"] * (1 - cost)
            cash += proceeds
            trades.append({**position, "exit_day": bar["day"], "exit": exit_price,
                           "pnl": proceeds - position["spent"]})
            position = None
        equity = cash + (position["quantity"] * bar["close"] if position else 0)
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        curve.append({"day": bar["day"], "equity": equity})
        if position is None and index >= 20 and bar["volume"]:
            if bar["close"] > max(prior["high"] for prior in bars[index - 20:index]):
                pending = bar["day"]
    benchmark_return = None
    if curve and curve[0]["day"] in benchmark and curve[-1]["day"] in benchmark:
        start = benchmark[curve[0]["day"]]
        benchmark_return = benchmark[curve[-1]["day"]] / start - 1
        for point in curve:
            close = benchmark.get(point["day"])
            point["nifty"] = capital * close / start if close is not None else None
    return {"trades": trades, "curve": curve, "open_position": position is not None,
            "net_return": curve[-1]["equity"] / capital - 1 if curve else None,
            "drawdown": drawdown, "benchmark_return": benchmark_return}


@router.get("/swing/{listing_id}")
def swing_run(listing_id: int, dataset: Dataset = "demo",
              capital: Annotated[float, Query(ge=100, le=1e12)] = 100000,
              risk_pct: Annotated[float, Query(gt=0, le=10)] = 1,
              stop_pct: Annotated[float, Query(gt=0, lt=100)] = 5,
              cost_bps: Annotated[float, Query(ge=0, le=1000)] = 10,
              slip_bps: Annotated[float, Query(ge=0, le=1000)] = 10):
    bars = stock_history(listing_id, dataset)["bars"]
    if len(bars) < 22:
        return {"available": False, "sessions": len(bars)}
    return {"available": True, **swing(bars, index_series(dataset), capital, risk_pct / 100,
                                       stop_pct / 100, cost_bps, slip_bps)}
