from collections.abc import Iterator
from contextlib import asynccontextmanager, suppress
import asyncio
import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Request, Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import and_, func, or_, select, tuple_
from sqlalchemy.orm import Session

from atlas import preferences, readers
from atlas.archive_view import router as archive_router
from atlas.timeline import router as timeline_router
from atlas.auth import protect_workspace, router as auth_router
from atlas.auto_eod import router as auto_eod_router
from atlas.dashboard import eod_dashboard, official_file, staged_peer
from atlas.db import Coverage, Listing, MasterDownload, Member, OfficialMaster, Quote, Rejection, Source, engine
from atlas.importer import listing_snapshot, master_snapshot
from atlas.market_calendar import router as market_calendar_router
from atlas.investment import router as investment_router
from atlas.notifications import router as notifications_router, worker as notification_worker
from atlas.personal import router as personal_router
from atlas.support import router as support_router
from atlas.disclosures import router as disclosures_router
from atlas.research import classifications, router as research_router

Dataset = Literal["demo", "real"]
Exchange = Literal["NSE", "BSE"]
MASTER_INPUTS = {
    "NSE": "NSE Securities Available for Trading exports EQUITY_L.csv (Mainboard) and SME_EQUITY_L.csv (SME)",
    "BSE": "BSE List of Securities equity listing-master export covering active Mainboard and SME shares, with security code, name, ISIN, equity classification and segment (or official exports for both segments)",
}


@asynccontextmanager
async def lifespan(_app):
    engine("demo")
    engine("real")
    worker = asyncio.create_task(notification_worker())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker


app = FastAPI(title="Stock Market Atlas", lifespan=lifespan)
app.middleware("http")(protect_workspace)
app.include_router(auth_router)
app.include_router(archive_router)
app.include_router(preferences.router)
app.include_router(readers.router)
app.include_router(timeline_router)
app.include_router(research_router)
app.include_router(auto_eod_router)
app.include_router(market_calendar_router)
app.include_router(personal_router)
app.include_router(notifications_router)
app.include_router(investment_router)
app.include_router(support_router)
app.include_router(disclosures_router)


def database(dataset: Dataset = "demo", request: Request = None) -> Iterator[Session]:
    from atlas.unified import view_engine
    target=view_engine(request,dataset) if request and request.url.path=="/api/dashboard" else engine(dataset)
    with Session(target) as session:
        yield session


DB = Annotated[Session, Depends(database)]


def latest_day(session):
    return session.scalar(select(func.max(Coverage.day)))


def basis(session, exchange, day):
    if day:
        coverage = session.get(Coverage, (exchange, day))
        if coverage:
            snapshot = session.get(Source, coverage.master_id)
            if snapshot.kind != "observed":
                return snapshot
    return listing_snapshot(session, exchange, day)


def source_data(source):
    return {"file": source.filename, "imported_at": source.imported_at}


def listing_data(listing, member):
    return {"id": listing.id, "exchange": listing.exchange, "key": listing.key,
            "isin": listing.isin, "company": member.company, "symbol": member.symbol,
            "segment": member.segment}


@app.get("/api/listings")
def listings(session: DB, q: str = "", exchange: Exchange | None = None,
             segment: Literal["Mainboard", "SME"] | None = None,
             status: Literal["matched", "missing", "not_imported", "no_trade", "stale"] | None = None,
             page: Annotated[int, Query(ge=1)] = 1,
             size: Annotated[int, Query(ge=1, le=100)] = 8,
             nifty_only: bool = False, dataset: Dataset = "demo"):
    day = latest_day(session)
    masters = [basis(session, venue, day) for venue in ("NSE", "BSE")]
    conditions = [Member.source_id.in_([master.id for master in masters if master])]
    if exchange:
        conditions.append(Listing.exchange == exchange)
    if segment:
        conditions.append(Member.segment == segment)
    if nifty_only:
        eligible = [key for key, row in classifications(dataset).items() if row["nifty50"] == "1"]
        conditions.append(tuple_(Listing.exchange, Listing.key).in_(eligible))
    if q.strip():
        conditions.append(or_(*(field.icontains(q.strip(), autoescape=True)
                                for field in (Member.company, Member.symbol, Listing.isin, Listing.key))))
    from sqlalchemy import case
    quote_volume = select(Quote.volume).where(Quote.listing_id == Listing.id, Quote.day == day).scalar_subquery()
    day_imported = select(Coverage.day).where(Coverage.exchange == Listing.exchange, Coverage.day == day).exists()
    older_quote = select(Quote.listing_id).where(Quote.listing_id == Listing.id, Quote.day < (day or "")).exists()
    price_status = case((quote_volume == 0, "no_trade"), (quote_volume.is_not(None), "matched"),
                        (older_quote, "stale"), (day_imported, "missing"), else_="not_imported")
    if status:
        conditions.append(price_status == status)
    statement = select(Listing, Member, price_status).join(Member).where(*conditions)
    total = session.scalar(select(func.count()).select_from(statement.subquery()))
    rows = session.execute(statement.order_by(func.lower(Member.company), Listing.exchange, Listing.id)
                           .offset((page - 1) * size).limit(size))
    return {"day": day, "total": total, "items": [
        {**listing_data(listing, member), "status": price_status}
        for listing, member, price_status in rows]}


@app.get("/api/dashboard")
def dashboard(session: DB, dataset: Dataset = "demo", exchange: Exchange | None = None,
              day: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None,
              q: str = "", sort: Literal["company", "symbol", "exchange", "segment", "close", "change", "volume"] = "company",
              descending: bool = False, page: Annotated[int, Query(ge=1)] = 1,
              size: Annotated[int, Query(ge=1, le=100)] = 15, latest_prices: bool = False,
              group_isin: bool = False, sector: str = "",
              segment: Literal["Mainboard", "SME"] | None = None,
              movement: Literal["gainers", "losers", "flat"] | None = None):
    return eod_dashboard(session, dataset, day, exchange, q, sort, descending, page, size,
                         classifications=classifications(dataset), latest_prices=latest_prices, group_isin=group_isin, sector=sector, segment=segment, movement=movement)


@app.get("/api/summary")
def summary(session: DB):
    day = latest_day(session)
    masters = [basis(session, venue, day) for venue in ("NSE", "BSE")]
    members = select(Listing.id, Listing.isin, Listing.exchange, Member.segment).join(Member).where(
        Member.source_id.in_([master.id for master in masters if master])).subquery()
    def count_rows(*conditions):
        return session.scalar(select(func.count()).select_from(members).where(*conditions))
    dual = select(members.c.isin).where(members.c.isin.is_not(None)).group_by(
        members.c.isin).having(func.count(func.distinct(members.c.exchange)) == 2)
    paired = select(Coverage.day).group_by(Coverage.day).having(func.count() == 2).subquery()
    comparison_day = session.scalar(select(func.max(paired.c.day)))
    return {"day": day, "comparison_day": comparison_day, "listings": count_rows(), "nse": count_rows(members.c.exchange == "NSE"),
            "bse": count_rows(members.c.exchange == "BSE"), "sme": count_rows(members.c.segment == "SME"),
            "dual": session.scalar(select(func.count()).select_from(dual.subquery()))}


@app.get("/api/compare/{listing_id}")
def compare(listing_id: int, session: DB, day: Annotated[str, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")], dataset: Dataset = "demo"):
    from datetime import date
    try:
        date.fromisoformat(day)
    except ValueError as error:
        raise HTTPException(422, "Invalid trade date") from error
    selected = session.get(Listing, listing_id)
    if selected is None:
        raise HTTPException(404, "Listing not found")
    title = session.scalar(select(Member).join(Source).where(Member.listing_id == listing_id)
                           .order_by(Source.day.desc()).limit(1))
    results = []
    for exchange in ("NSE", "BSE"):
        master = basis(session, exchange, day)
        identity = (Listing.id == selected.id if exchange == selected.exchange or not selected.isin
                    else Listing.isin == selected.isin)
        matches = session.execute(select(Listing, Member).join(Member).where(
            Listing.exchange == exchange, identity, Member.source_id == (master.id if master else None)
        )).all()
        row = matches[0] if len(matches) == 1 else None
        if row is None:
            if len(matches) > 1:
                reason = "Multiple listings share this ISIN on the selected date."
            elif not master:
                reason = "No security master available for this exchange on the selected date."
            elif selected.isin is None and exchange != selected.exchange:
                reason = "This listing has no ISIN to link across exchanges."
            else:
                reason = ("No matching BSE scrip was observed on this date." if master.kind == "observed"
                          else "No matching listing in the exchange master for this date.")
            results.append({"exchange": exchange, "listing": None, "quote": None, "reason": reason})
            continue
        listing, member = row
        quote = session.get(Quote, (listing.id, day))
        details, reason = None, None
        if quote and dataset == "real" and not quote.volume:
            reason = "No trade: the source row reports zero volume."
        elif quote:
            details = {"open": quote.open, "high": quote.high, "low": quote.low, "close": quote.close,
                       "volume": str(quote.volume), **source_data(session.get(Source, quote.source_id))}
        else:
            rejected = session.scalar(select(Rejection.reason).join(Source).where(
                Rejection.key == listing.key, Source.kind == "daily", Source.day == day,
                Source.exchange == exchange).order_by(Rejection.id).limit(1))
            if rejected:
                reason = f"Source row rejected: {rejected}."
            elif session.get(Coverage, (exchange, day)):
                reason = "No quote row in the imported files for this date."
            else:
                reason = "No daily file imported for this exchange and date."
        results.append({"exchange": exchange, "listing": listing_data(listing, member),
                        "quote": details, "reason": reason})
    ready = all(item["quote"] and int(item["quote"]["volume"]) > 0 for item in results)
    evidence = []
    if dataset == "real":
        for item in results:
            if item["quote"]:
                evidence.append({"exchange": item["exchange"], "quote": item["quote"], "status": "imported"})
            elif (item["exchange"] != selected.exchange and
                  session.get(Coverage, (item["exchange"], day)) is None):
                staged = staged_peer(item["exchange"], day, selected.isin)
                if staged:
                    evidence.append({**staged, "status": "source"})
    venues = [{**item, "quote": None} for item in results] if dataset == "real" and not ready else results
    return {"day": day, "listing": listing_data(selected, title), "venues": venues, "ready": ready,
            "evidence": evidence}


@app.get("/api/listing-coverage")
def listing_coverage(session: DB, dataset: Dataset = "demo",
                     day: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None):
    day = day or latest_day(session)
    exchanges = []
    for exchange, required in MASTER_INPUTS.items():
        snapshot = master_snapshot(session, exchange)
        download = session.get(MasterDownload, snapshot.id) if snapshot else None
        official = session.get(OfficialMaster, snapshot.id) if snapshot else None
        counts = {}
        if snapshot:
            counts = {segment: (count, priced) for segment, count, priced in session.execute(
                select(Member.segment, func.count(), func.count(Quote.listing_id))
                .select_from(Member).outerjoin(Quote, and_(Quote.listing_id == Member.listing_id, Quote.day == day))
                .where(Member.source_id == snapshot.id).group_by(Member.segment))}
        segments = [{"name": segment, "listings": counts.get(segment, (0, 0))[0] if snapshot else None,
                     "priced": counts.get(segment, (0, 0))[1] if snapshot and day else None}
                    for segment in ("Mainboard", "SME")]
        verified = bool(official and all(item["listings"] for item in segments))
        observed = None
        if dataset == "real" and exchange == "BSE" and not verified:
            observed_query = select(Member.listing_id).join(Source).where(
                Source.exchange == exchange, Source.kind == "observed")
            total = session.scalar(select(func.count()).select_from(observed_query.distinct().subquery()))
            if total:
                observed = {"listings": total,
                            "quoted_on_date": session.scalar(select(func.count()).select_from(observed_query.where(Source.day == day).distinct().subquery()))}
        exchanges.append({"exchange": exchange, "verified": verified, "observed": observed,
                          "required": required if dataset == "real" and not verified else None,
                          "files": json.loads(official.files) if official else ([snapshot.filename] if snapshot else []),
                          "effective_day": (snapshot.day or None) if snapshot else None,
                          "downloaded_on": download.downloaded_on if download else None,
                          "time_zone": download.time_zone if download else None,
                          "segments": segments})
    status = "Demo" if dataset == "demo" else (
        "Complete" if all(item["verified"] for item in exchanges) else "Partial")
    return {"day": day, "status": status, "exchanges": exchanges}


@app.get("/api/coverage")
def coverage(session: DB, exchange: Exchange | None = None,
             page: Annotated[int, Query(ge=1)] = 1):
    expected = select(func.count()).select_from(Member).where(
        Member.source_id == Coverage.master_id).correlate(Coverage).scalar_subquery()
    matched = select(func.count()).select_from(Quote).join(Listing).where(
        Listing.exchange == Coverage.exchange, Quote.day == Coverage.day).correlate(Coverage).scalar_subquery()
    rejected = select(func.count()).select_from(Rejection).join(Source).where(
        Source.kind == "daily", Source.exchange == Coverage.exchange,
        Source.day == Coverage.day).correlate(Coverage).scalar_subquery()
    statement = select(Coverage, expected, matched, rejected)
    if exchange:
        statement = statement.where(Coverage.exchange == exchange)
    total = session.scalar(select(func.count()).select_from(statement.subquery()))
    rows = session.execute(statement.order_by(Coverage.day.desc(), Coverage.exchange).offset((page - 1) * 12).limit(12))
    return {"total": total, "items": [
        {"exchange": item.exchange, "day": item.day, "expected": None if master.kind == "observed" else count, "matched": found,
         "missing": None if master.kind == "observed" else count - found, "rejected": invalid,
         "observed": master.kind == "observed",
         "master": {**source_data(master), "effective_day": master.day if master.kind == "master" else None}}
        for item, count, found, invalid in rows
        for master in [session.get(Source, item.master_id)]]}


@app.get("/api/imports")
def imports(session: DB, dataset: Dataset = "demo"):
    sources = session.scalars(select(Source).order_by(Source.id.desc()).limit(50)).all()
    recent = latest_day(session)
    expected = {
        ("NSE", "master"): MASTER_INPUTS["NSE"],
        ("BSE", "master"): MASTER_INPUTS["BSE"],
        ("NSE", "daily"): "NSE CM-UDiFF Common Bhavcopy Final ZIP",
        ("BSE", "daily"): "BSE Equity UDiFF bhavcopy ZIP",
    }
    pending = []
    staged = []
    for (venue, kind), name in expected.items():
        present = (master_snapshot(session, venue, None) if kind == "master" else
                   recent and session.get(Coverage, (venue, recent)))
        if not present and dataset == "real" and recent and kind == "daily":
            filename, records = official_file(venue, recent)
            if filename:
                staged.append({"exchange": venue, "day": recent, "file": filename, "rows": len(records)})
                continue
        if not present:
            pending.append(name + (f" for {recent}" if recent and kind == "daily" else ""))
    rejected = dict(session.execute(select(Rejection.source_id, func.count()).group_by(Rejection.source_id)).all())
    reasons = session.execute(select(Source.exchange, Source.day, Rejection.reason, func.count())
                              .join(Rejection).group_by(Source.exchange, Source.day, Rejection.reason)
                              .order_by(Source.day.desc(), Source.exchange, Rejection.reason).limit(20))
    return {"pending": pending, "staged": staged, "rejection_reasons": [
        {"exchange": venue, "day": day, "reason": reason, "count": count, "category": (
             "Outside configured equity series" if reason in ("Unexpected value for SctySrs", "Outside the BSE equity trading groups") else
             "No match in supplied master" if "absent from" in reason else "Invalid or duplicate record")}
        for venue, day, reason, count in reasons], "items": [
        {**source_data(source), "exchange": source.exchange, "kind": source.kind,
         "day": source.day or None, "accepted": source.accepted, "rejected": rejected.get(source.id, 0),
         "downloaded_on": download.downloaded_on if download else None,
         "time_zone": download.time_zone if download else None}
        for source in sources for download in [session.get(MasterDownload, source.id)]]}


@app.get("/api/health")
def health():
    return {"status": "ok"}


frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend.is_dir():
    @app.get("/atlas-market.js", include_in_schema=False)
    def market_module():
        from atlas.market_ui import market_script
        return Response(market_script(frontend), media_type="application/javascript")

    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    @app.get("/workspace/", include_in_schema=False)
    def workspace_page():
        html = (frontend / "index.html").read_text(encoding="utf-8")
        html = html.replace("</head>", '<script src="/atlas-defaults.js"></script><script src="/atlas-options.js"></script></head>')
        html = html.replace("#f6f8f7", "#080808")
        html = html.replace('/assets/index-DzPcVNUc.js', '/atlas-market.js')
        return HTMLResponse(html.replace('<script type="module"', '<script src="/atlas-dates.js"></script><script type="module"').replace("</head>", '<link rel="stylesheet" href="/atlas-theme.css"><script defer src="/atlas-nav.js"></script></head>'))

    @app.get("/login/", include_in_schema=False)
    @app.get("/login/index.html", include_in_schema=False)
    def login_page():
        html = (frontend / "login/index.html").read_text("utf8")
        return HTMLResponse(html.replace("</head>", """<link rel="stylesheet" href="/atlas-theme.css">
<script>try{let t=localStorage.getItem('atlas.loginTheme')
if(t==='light'||(t==='system'&&matchMedia('(prefers-color-scheme: light)').matches))
document.documentElement.dataset.skin='light'}catch{}</script></head>"""))

    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
