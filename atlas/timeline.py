"""Imported data only. Historical queries are bounded by listing and trading date."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
from calendar import monthrange
from pathlib import Path
import argparse
import json
import sqlite3
from typing import Literal
from urllib.parse import urlsplit

from atlas.unified import view_engine, label
from fastapi import Request, APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select, or_
from sqlalchemy.orm import Session

from atlas import actions
from atlas.auto_eod import root, hours, import_final, FINAL, MAX_BYTES
from atlas.db import Listing, Member, Source, Quote, IntradayBar, engine
from atlas.disclosures import Bundle, folder, metrics
from atlas.gdelt import IndexedHeadline
from atlas.market_calendar import IST, month_before, read_calendar, scheduled_session, schedule_days
from atlas.notifications import Headline

router = APIRouter()
pages = Path(__file__).with_name("travel")


@router.get("/stock-time-travel")
def page():
    return FileResponse(pages / "index.html")


@router.get("/atlas-nav.js")
def navigation():
    return FileResponse(pages / "nav.js", media_type="application/javascript")


@router.get("/api/time-travel/coverage")
def coverage(request: Request = None):
    path = root().resolve() / "real.sqlite3"
    if not path.is_file():
        raise HTTPException(404, "No Imported database. Check ATLAS_DATA_DIR.")
    with closing(view_engine(request).raw_connection()) as conn:
        db=conn.driver_connection
        db.row_factory = sqlite3.Row
        result = []
        for venue in ("NSE", "BSE"):
            row = db.execute("""SELECT min(q.day) AS first, max(q.day) AS latest,
                count(*) AS records, count(distinct q.day) AS sessions,
                count(distinct q.listing_id) AS priced_listings FROM quotes q
                JOIN listings l ON l.id=q.listing_id WHERE l.exchange=?""", (venue,)).fetchone()
            years = [year for year in (2026, 2027) if read_calendar(venue, year)]
            result.append(dict(row, exchange=venue, calendar_years=years,
                               calendar_through=f"{max(years)}-12-31" if years else None))
        db.row_factory=None
        return result


@router.get("/api/time-travel/search")
def search(q: str = Query("", max_length=100), exchange: Literal["NSE", "BSE", ""] = "",
           offset: int = Query(0, ge=0)):
    with Session(engine("real")) as db:
        # One display record per exchange listing, including formerly active securities.
        latest = select(Member.source_id).join(Source).where(
            Member.listing_id == Listing.id).order_by(Source.day.desc(), Source.id.desc()).limit(1).correlate(Listing)
        query = select(Listing, Member).join(Member).where(Member.source_id == latest.scalar_subquery())
        if exchange:
            query = query.where(Listing.exchange == exchange)
        if q.strip():
            query = query.where(or_(*(field.icontains(q.strip(), autoescape=True)
                               for field in (Listing.key, Listing.isin, Member.company, Member.symbol))))
        return [dict(id=l.id, exchange=l.exchange, key=l.key, symbol=m.symbol, name=m.company, isin=l.isin)
                for l, m in db.execute(query.order_by(Member.symbol, Listing.id).offset(offset).limit(21))]


def events_and_facts(db, listing, start, end, quote):
    events = {}
    first = datetime.combine(start, time.min, IST).isoformat()
    stop = datetime.combine(end + timedelta(days=1), time.min, IST).isoformat()
    query = select(Headline, IndexedHeadline.id).outerjoin(IndexedHeadline, Headline.id == IndexedHeadline.id).where(
        Headline.published >= first, Headline.published < stop,
        ("," + Headline.listings + ",").contains(f",{listing.id},")).order_by(Headline.published.desc())
    for article, indexed in db.execute(query):
        if urlsplit(article.url).scheme == "https":
            events[article.url] = dict(day=article.published[:10], title=article.title, url=article.url,
                                       source=article.source, kind="Indexed" if indexed else "Published")
    for event in actions.linked(actions.index(end), listing):
        if event.day >= str(start):
            events[event.uid] = dict(day=event.day, title=event.title, url=event.url,
                source=event.exchange, kind=event.kind, published=event.published,
                summary=event.summary, record=event.record, factor=str(event.factor),
                isin=event.isin, new_isin=event.new_isin)
    candidates = []
    for path in folder().glob("*.json") if listing.isin else []:
        bundle = Bundle.model_validate_json(path.read_bytes())
        for company in bundle.companies:
            if company.isin == listing.isin and company.verified_on <= end:
                candidates.append(company)
                for source in [*company.filings, *(row.source for row in company.statements + company.shareholding)]:
                    if start <= source.published <= end:
                        events[source.url] = dict(day=source.published, title=source.title, url=source.url,
                                                  source=source.document, kind="Filed")
    facts = {}
    if candidates:
        company = max(candidates, key=lambda c: c.verified_on)
        statements = [s for s in company.statements if s.end <= end and s.source.published <= end]
        ownership = [s for s in company.shareholding if s.end <= end and s.source.published <= end]
        company = company.model_copy(update={"statements": statements})
        facts["verified"] = company.verified_on
        facts["ownership"] = max(ownership, key=lambda s: s.end, default=None)
        facts["reports"] = []
        for period in ("Quarterly", "Annual"):
            report = max((s for s in statements if s.period == period), key=lambda s: (s.end, s.basis == "Consolidated"), default=None)
            if report:
                facts["reports"].append(dict(report=report, ratios=[m for m in metrics(company, report, quote)
                                                                   if m["value"] is not None]))
    return sorted(events.values(), key=lambda e: str(e["day"]), reverse=True), facts


@router.get("/api/time-travel/evidence/{listing_id}")
def evidence(listing_id: int, since: date, until: date):
    if not 1900 <= since.year or since > until or until > datetime.now(IST).date():
        raise HTTPException(422, "Check evidence dates")
    with Session(engine("real")) as db:
        listing = db.get(Listing, listing_id)
        if not listing:
            raise HTTPException(404, "Listing unavailable")
        quote = db.scalar(select(Quote).where(Quote.listing_id == listing_id,
            Quote.day <= until.isoformat()).order_by(Quote.day.desc()).limit(1))
        events, facts = events_and_facts(db, listing, since, until, quote)
        return dict(events=events, facts=facts)


def pct(value, base):
    return round((float(value) / float(base) - 1) * 100, 3) if base else None


@router.get("/api/time-travel/history/{listing_id}")
def history(listing_id: int, months: Literal["3", "6", "12", "60"] = "3", as_of: date | None = None, since: date | None = None, adjusted: bool = False, request: Request = None):
    today = datetime.now(IST).date()
    end = as_of or today
    if end > today or end.year < 1906:
        raise HTTPException(422, "Choose a past or current date.")
    start = end
    for _ in range(int(months)):
        start = month_before(start.replace(day=1))
    start = start.replace(day=min(end.day, monthrange(start.year, start.month)[1]))
    if since:
        if since > end or since.year < 1900:
            raise HTTPException(422, "Invalid date range")
        start = since
    with Session(view_engine(request)) as db:
        listing = db.get(Listing, listing_id)
        if not listing:
            raise HTTPException(404, "Listing unavailable")
        base = select(Quote).where(Quote.listing_id == listing_id)
        prior = db.scalar(base.where(Quote.day < start.isoformat()).order_by(Quote.day.desc()).limit(1))
        quotes = list(db.scalars(base.where(Quote.day.between(start.isoformat(), end.isoformat())).order_by(Quote.day)))
        previous = prior
        rows = []
        for q in quotes:
            rows.append(dict(day=q.day, open=q.open, high=q.high, low=q.low, close=q.close, volume=q.volume, origin=label(db,q.source_id),
                             previous_day=previous.day if previous else None,
                             change=pct(q.close, previous.close if previous else None)))
            previous = q
        events, facts = events_and_facts(db, listing, start, end, quotes[-1] if quotes else None)
        if adjusted:
            notices = actions.linked(actions.index(end), listing)
            actions.adjust(rows, notices)
            last = float(prior.close) / float(actions.factor(notices, prior.day)) if prior else None
            for row in rows:
                row["change"] = pct(row["close"], last)
                last = row["close"]
        known = {row["day"] for row in rows}
        calendars = {y: read_calendar(listing.exchange, y) for y in range(start.year, end.year + 1)}
        gaps, unknown = [], 0
        for day in schedule_days(start, end):
            session = scheduled_session(day, calendars[day.year])
            if session is None:
                unknown += 1
            elif session and day.isoformat() not in known:
                gaps.append(day.isoformat())
        return dict(start=start, end=end, rows=rows, events=events, facts=facts, gaps=gaps,
                    unknown_calendar_days=unknown, adjusted=adjusted, change=pct(rows[-1]["close"], rows[0]["close"]) if len(quotes)>1 else None)


def session_view(db, listing, day, full, now):
    window = hours(listing.exchange, day)
    start = datetime.combine(day, time(9, 30), IST)
    status = "Unknown schedule" if window is None else "Market closed"
    if window:
        opening, close = [datetime.combine(day, t, IST) for t in window[1:]]
        start = opening if full or window[1:] != (time(9,15), time(15,30)) else max(start, opening)
        if opening <= now < close:
            status = "No completed bars"
    bars = list(db.scalars(select(IntradayBar).where(IntradayBar.listing_id == listing.id,
                IntradayBar.day == day.isoformat(), IntradayBar.timestamp > start.isoformat(),
                IntradayBar.timestamp <= now.isoformat()).order_by(IntradayBar.timestamp)))
    prior = db.scalar(select(Quote).where(Quote.listing_id == listing.id, Quote.day < day.isoformat())
                      .order_by(Quote.day.desc()).limit(1))
    if bars and status == "No completed bars":
        age = (now - datetime.fromisoformat(bars[-1].timestamp)).total_seconds()
        width = bars[-1].interval * 60
        status = "Stale" if age > 3*width + 90 else "Delayed" if age > width + 75 else "Recent completed bars"
    feed = root() / "live-bars-status.json"
    state = {}
    if feed.is_file() and (root() / "live-bars.json").is_file():
        info = json.loads(feed.read_text())
        state = {k: info.get(k) for k in ("state", "checked", "retry_at")}
    return dict(status=status, worker=state, finish=window[2].strftime("%H:%M") if window else None, start=start, baseline=prior.close if prior else None,
                baseline_day=prior.day if prior else None,
                rows=[dict(day=b.timestamp, open=b.open, high=b.high, low=b.low, close=b.close,
                           interval=b.interval, volume=b.volume, change=pct(b.close, prior.close if prior else None))
                      for b in bars])


@router.get("/api/time-travel/session/{listing_id}")
def session_data(listing_id: int, full: bool = False, day: date | None = None):
    now = datetime.now(IST)
    with Session(engine("real")) as db:
        listing = db.get(Listing, listing_id)
        if not listing:
            raise HTTPException(404, "Listing unavailable")
        return session_view(db, listing, day or now.date(), full, now)


@router.get("/api/time-travel/market")
def market(since: date, until: date, exchange: Literal["NSE","BSE"], offset: int = Query(0, ge=0),
           q: str = Query("", max_length=100), adjusted: bool = False, request: Request = None):
    if since > until or until > datetime.now(IST).date() or since.year < 1900:
        raise HTTPException(422, "Check date range")
    with Session(view_engine(request)) as db:
        latest = select(Member.source_id).join(Source).where(Member.listing_id == Listing.id,
            True if hasattr(db.bind,"atlas_sources") else Source.day <= until.isoformat()).order_by(Source.day.desc(), Source.id.desc()).limit(1).correlate(Listing)
        query = select(Listing, Member).join(Member).where(Listing.exchange == exchange,
            Member.source_id == latest.scalar_subquery(), select(Quote.day).where(Quote.listing_id == Listing.id,
            Quote.day.between(since.isoformat(), until.isoformat())).exists())
        if q.strip():
            query = query.where(or_(*(field.icontains(q.strip(), autoescape=True)
                                for field in (Listing.key, Listing.isin, Member.company, Member.symbol))))
        page = db.execute(query.order_by(Member.symbol, Listing.id).offset(offset).limit(21)).all()
        if not page:
            return {"items": [], "more": False}
        ids = [l.id for l, m in page[:20]]
        rows = {i: [] for i in ids}
        for row in db.scalars(select(Quote).where(Quote.listing_id.in_(ids),
                Quote.day.between(since.isoformat(), until.isoformat())).order_by(Quote.listing_id, Quote.day)):
            rows[row.listing_id].append(row)
        dates = set(db.scalars(select(Source.day).where(Source.kind=="daily",Source.exchange==exchange,
                           Source.day.between(since.isoformat(),until.isoformat()))))
        if hasattr(db.bind,"atlas_counts"):
            dates={d for d in db.bind.atlas_counts[exchange] if since.isoformat()<=d<=until.isoformat()}
        items = []
        notices = actions.index(until) if adjusted else {}
        for l,m in page[:20]:
            bars = rows[l.id]
            origins=sorted({label(db,b.source_id) for b in bars})
            if actions.linked(notices, l):
                from types import SimpleNamespace
                bars = [SimpleNamespace(**r) for r in actions.adjust(
                    [dict(day=b.day, open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
                     for b in bars], actions.linked(notices, l))]
            items.append(dict(id=l.id, symbol=m.symbol, name=m.company, exchange=exchange, key=l.key,
                origin=" + ".join(origins), first=bars[0].day, last=bars[-1].day, start=bars[0].close, end=bars[-1].close,
                change=pct(bars[-1].close,bars[0].close) if len(bars)>1 else None,
                high=max(float(b.high) for b in bars), low=min(float(b.low) for b in bars),
                volume=sum(b.volume for b in bars), sessions=len(bars), available=len(dates)))
        return dict(items=items, more=len(page)>20)


def archive(exchange, start, end, directory, apply):
    if not directory.is_dir():
        raise ValueError("Check history folder")
    if start > end or end > datetime.now(IST).date() or (end-start).days > 1830:
        raise ValueError("Choose up to five years ending no later than today.")
    files = {}
    for path in directory.rglob("*"):
        match = FINAL.fullmatch(path.name)
        if match and path.is_file() and match[1].upper() == exchange:
            day = date.fromisoformat(match[2])
            if start <= day <= end:
                if day in files or path.stat().st_size > MAX_BYTES:
                    raise ValueError(f"Duplicate or oversized input for {day}")
                files[day] = path

    with closing(sqlite3.connect((root().resolve()/"real.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
        existing = {r[0] for r in db.execute("SELECT DISTINCT q.day FROM quotes q JOIN listings l ON q.listing_id=l.id WHERE l.exchange=?", (exchange,))}
        if apply and files:
            backup = root()/datetime.now(IST).strftime("before-history-%Y%m%d-%H%M%S-%f.sqlite3")
            with closing(sqlite3.connect(backup)) as target:
                db.backup(target)
            print("Backup", backup)
    for day in schedule_days(start, end):
        if day.isoformat() in existing:
            continue
        window = hours(exchange, day)
        if window == ():
            if day in files:
                print(day, "closed, verify calendar")
            continue
        if day == datetime.now(IST).date() and (not window or datetime.now(IST) <
                datetime.combine(day,window[2],IST)+timedelta(minutes=30)):
            print(day, "not yet eligible")
            continue
        if day not in files:
            print(day, "awaiting verified final" if day == datetime.now(IST).date() else "missing" if window else "calendar unknown")
            continue
        path = files[day]
        if apply:
            import_final(exchange, day.isoformat(), path.name, path.read_bytes())
        print(day, "imported" if apply else "candidate", path.name, "schedule unknown" if window is None else "")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", choices=["NSE","BSE"])
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.archive:
        if not all([args.start, args.end, args.folder]):
            parser.error("Supply --start --end --folder")
        archive(args.archive, args.start, args.end, args.folder, args.apply)
    else:
        print(json.dumps(coverage(), indent=2))


@router.get("/atlas-dates.js")
def date_component():
    return FileResponse(pages / "dates.js", media_type="application/javascript")


@router.get("/api/time-travel/dates")
def calendar_days(listing_id: int | None = None, live: bool = False, request: Request = None):
    from atlas.db import Coverage
    from atlas.auto_eod import config_for, PUBLICATION_DELAY
    now = datetime.now(IST)
    result = {}
    with Session(engine("real") if live else view_engine(request)) as db:
        for ex in ("NSE", "BSE"):
            query = select(Coverage.day).where(Coverage.exchange == ex)
            if live or listing_id:
                model = IntradayBar if live else Quote
                query = select(model.day).join(Listing, Listing.id == model.listing_id).where(Listing.exchange == ex)
                if listing_id:
                    query = query.where(model.listing_id == listing_id)
            days = sorted(db.scalars(query.distinct()))
            due, closed, opened = [], [], []
            for year in range(min(2026, now.year), now.year + 1):
                cal = read_calendar(ex, year)
                for d in schedule_days(date(year, 1, 1), min(now.date(), date(year, 12, 31))):
                    window = scheduled_session(d, cal)
                    if window == ():
                        closed.append(d.isoformat())
                    elif window:
                        opened.append(d.isoformat())
                        if now >= datetime.combine(d, window[2], IST) + PUBLICATION_DELAY:
                            due.append(d.isoformat())
            result[ex] = dict(days=days, sources=getattr(db.bind,"atlas_counts",{}).get(ex,{}), closed=closed, opened=opened, due=due,
                              configured=bool(config_for(ex)[0]))
    return dict(today=now.date(), venues=result)


@router.get("/atlas-theme.css")
def atlas_theme():
    return FileResponse(pages / "theme.css", media_type="text/css")
