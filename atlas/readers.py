"""Independent source clocks. Personal RSS is isolated from shared news tables."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx
from fastapi import APIRouter, HTTPException, Request, Query
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from atlas import actions, auth, gdelt, notifications as n, nse_announcements as nse
from atlas.db import engine, Listing, Member
from atlas.market_calendar import IST
from atlas.preferences import personal, read, account

router = APIRouter()
FEEDS = ("markets", "companies")


def mint_enabled():
    if not auth.account_path().is_file():
        return False
    with closing(sqlite3.connect(auth.account_path())) as db:
        return read(db, "owner").mint


def fetch(channel):
    if channel not in FEEDS:
        raise ValueError("Unknown channel")
    try:
        with httpx.stream("GET", "https://www.livemint.com/rss/" + channel, timeout=10) as r:
            if r.status_code != 200:
                retry = r.headers.get("retry-after", "")
                delay = timedelta(seconds=int(retry)) if re.fullmatch(r"\d{1,8}", retry) else None
                raise gdelt.FeedError(f"HTTP {r.status_code}", delay, rate_limited=r.status_code == 429)
            body = bytearray()
            for part in r.iter_bytes():
                body.extend(part)
                if len(body) > nse.LIMIT:
                    raise gdelt.FeedError("Feed too large")
            return bytes(body)
    except httpx.RequestError:
        raise gdelt.FeedError("Mint connection failed or timed out") from None


def parse(payload, aliases, now):
    if len(payload) > nse.LIMIT or re.search(rb"<!\s*(DOCTYPE|ENTITY)", payload.replace(b"\0", b""), re.I):
        raise gdelt.FeedError("Invalid XML")
    try:
        items = ElementTree.fromstring(payload).findall("./channel/item")
    except ElementTree.ParseError:
        raise gdelt.FeedError("Invalid XML") from None
    rows = {}
    for item in items:
        title = " ".join(item.findtext("title", "").split())
        link = item.findtext("link", "").strip().split("#")[0]
        try:
            url = urlsplit(link)
            stamp = parsedate_to_datetime(item.findtext("pubDate", ""))
            if stamp.utcoffset() is None or stamp > now:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        if url.scheme == "https" and url.netloc in ("www.livemint.com", "livemint.com") and 0 < len(title) <= 300:
            rows[link] = dict(title=title, url=link, source="Mint", kind="Published",
                              stamp=stamp.astimezone(IST).isoformat(), ids=gdelt.matched_stocks(title, aliases)[:100])
    if not rows:
        raise gdelt.FeedError("No eligible entries")
    return list(rows.values())


def cached(db, channel):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='personal_rss'").fetchone():
        row = db.execute("SELECT body FROM personal_rss WHERE channel=?", (channel,)).fetchone()
        if row:
            return json.loads(row[0])
    return {"rows": []}


def refresh(channel):
    now = datetime.now(IST)
    with closing(sqlite3.connect(auth.account_path())) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not read(db, "owner").mint:
            return "Disabled"
        state = cached(db, channel)
        if state.get("next", "") > now.isoformat():
            return "Cooldown"
        db.execute("CREATE TABLE IF NOT EXISTS personal_rss(channel TEXT PRIMARY KEY, body TEXT)")
        state.update(next=(now + gdelt.INTERVAL).isoformat(), attempt=now.isoformat())
        def save():
            db.execute("INSERT OR REPLACE INTO personal_rss VALUES (?,?)", (channel, json.dumps(state)))
            db.commit()
        save()
        try:
            payload = fetch(channel)
            with Session(engine("real")) as session:
                rows = parse(payload, gdelt.verified_aliases(session), now)
            state.update(last=now.isoformat(), error=None, rows=rows, delay=1800)
        except gdelt.FeedError as e:
            wait = gdelt.cooldown(e, gdelt.INTERVAL, timedelta(seconds=state.get("delay", 1800)))
            state.update(error=str(e), delay=wait.total_seconds(), next=(now + wait).isoformat())
        save()
        return state["error"] or "Refreshed"


def run(include_personal=True):
    jobs = {"GDELT": n.refresh_gdelt}
    if nse.enabled():
        jobs["NSE"] = lambda: n.refresh_feed(2, nse.fetch_rss, nse.parse_rss, announcement=True)
    if include_personal and auth.account_path().is_file():
        for name in FEEDS:
            jobs["Mint " + name] = lambda name=name: refresh(name)
    results = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {name: pool.submit(job) for name, job in jobs.items()}
        for name, future in pending.items():
            try:
                results[name] = future.result()
            except Exception:
                results[name] = "Source check failed"
    return results


@router.post("/api/readers")
def manual(request: Request):
    auth.local_auth(request)
    account(request)
    return run(personal(request))


@router.get("/api/readers")
def archive(request: Request, user: n.Owner, since: date, until: date, q: str = "", company: str = "",
            source: str = "", watch: bool = False, offset: int = Query(0, ge=0)):
    account(request)
    if since > until or until == date.max or (until - since).days > 1830:
        raise HTTPException(422, "Check archive dates")
    state, records = {}, []
    with Session(engine("real")) as db:
        prefs = db.get(n.Profile, user)
        ids = {int(x) for x in (prefs.watchlist if prefs else "").split(",") if x.isdigit()} if watch else None
        if company.strip():
            matches = set(db.scalars(select(Member.listing_id).join(Listing).where(
                Member.company.icontains(company, autoescape=True) | Member.symbol.icontains(company, autoescape=True) |
                Listing.isin.icontains(company, autoescape=True))))
            ids = matches if ids is None else ids & matches
        for i, name, enabled in [(1, "GDELT", gdelt.enabled()), (2, "NSE", nse.enabled())]:
            row = db.get(gdelt.NewsRefresh, i)
            state[name] = dict(last=row.last_success if row else None, error=row.error if row else None,
                               next=(n.gdelt_next_check(row,datetime.now(IST)).isoformat() if i == 1 else
                                     row.next_attempt if row else None), enabled=enabled)
        query = select(n.Headline, gdelt.IndexedHeadline.id).outerjoin(
            gdelt.IndexedHeadline, gdelt.IndexedHeadline.id == n.Headline.id).where(
            n.Headline.published >= str(since), n.Headline.published < str(until + timedelta(days=1)))
        for h, indexed in db.execute(query):
            records.append(dict(title=h.title, source=h.source, url=h.url, stamp=h.published,
                                kind="Indexed" if indexed else "Published", ids=[int(i) for i in h.listings.split(",") if i]))
        for event in actions.load():
            if str(since) <= event.day <= str(until) and event.public_day <= until:
                ident = db.scalar(select(Listing.id).filter_by(exchange=event.exchange,key=event.key)
                                  .where(Listing.isin.in_([event.isin, event.new_isin])))
                records.append(dict(title=event.title, source=event.exchange, url=event.url, stamp=event.day,
                                    kind=event.kind, ids=[ident], published=event.published))
    if personal(request) and mint_enabled():
        with closing(sqlite3.connect(auth.account_path())) as db:
            for channel in FEEDS:
                data = cached(db, channel)
                data["headlines"] = data.pop("rows")
                records.extend(data["headlines"])
                state["Mint " + channel] = dict(data, enabled=True)
    valid = {(r["url"],r["kind"]):r for r in records if str(since) <= r["stamp"][:10] <= str(until)
             and (ids is None or ids.intersection(r["ids"])) and q.casefold() in r["title"].casefold()
             and source.casefold() in r["source"].casefold() and r["url"].startswith("https://")}
    with Session(engine("real")) as db:
        for name, details in state.items():
            if name.startswith("Mint "):
                details["latest"] = max((r["stamp"] for r in details.pop("headlines", [])), default=None)
            else:
                clause = (n.Headline.id.in_(select(gdelt.IndexedHeadline.id)) if name=="GDELT"
                          else n.Headline.source==nse.SOURCE)
                details["latest"] = db.scalar(select(func.max(n.Headline.published)).where(clause))
    rows = sorted(valid.values(), key=lambda r:r["stamp"], reverse=True)
    return dict(status=state, count=len(rows), dates=sorted({r["stamp"][:10] for r in rows}),
                items=rows[offset:offset+40])
