"""Local profile inbox, authorized headline ingestion and imported quote alerts."""
import asyncio
import logging
import os
import re
import secrets
from datetime import datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, HttpUrl, AwareDatetime, TypeAdapter
from sqlalchemy import select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from atlas import gdelt, nse_announcements
from atlas.db import Base, IntradayBar, Listing, Member, Quote, Source, engine
from atlas.market_calendar import IST, read_calendar, scheduled_session

router = APIRouter(prefix="/api/notifications")
log = logging.getLogger(__name__)
FRESH = timedelta(minutes=15)
NEWS_TIME = time(9, 30)
Price = Annotated[Decimal, Field(gt=0, le=10**10, max_digits=16, decimal_places=6)]


class Profile(Base):
    __tablename__ = "notification_profiles"
    id: Mapped[str] = mapped_column(primary_key=True)
    news: Mapped[str] = mapped_column(default="off")
    digest: Mapped[bool] = mapped_column(default=False)
    watchlist: Mapped[str] = mapped_column(default="")


class Alert(Base):
    __tablename__ = "price_alerts"
    id: Mapped[str] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(index=True)
    listing_id: Mapped[int]
    side: Mapped[str]
    target: Mapped[str]
    mode: Mapped[str]
    state: Mapped[str] = mapped_column(default="Active")
    expires: Mapped[str | None]
    cursor: Mapped[str]


class Trigger(Base):
    __tablename__ = "price_alert_notifications"
    id: Mapped[str] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(index=True)
    listing_id: Mapped[int]
    side: Mapped[str]
    target: Mapped[str]
    price: Mapped[str]
    quote_at: Mapped[str]
    mode: Mapped[str]
    published: Mapped[str]


class Headline(Base):
    __tablename__ = "news_headlines"
    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    source: Mapped[str]
    url: Mapped[str] = mapped_column(unique=True)
    published: Mapped[str] = mapped_column(index=True)
    listings: Mapped[str]


class Read(Base):
    __tablename__ = "notification_reads"
    owner: Mapped[str] = mapped_column(primary_key=True)
    item: Mapped[str] = mapped_column(primary_key=True)


class Settings(BaseModel):
    news: Literal["all", "watchlist", "off"]
    digest: bool = False


class Watchlist(BaseModel):
    ids: list[int] = Field(max_length=10000)


class Targets(BaseModel):
    buy: Price | None = None
    sell: Price | None = None
    expiry: Literal["today", "until"] = "until"
    acknowledge: bool = False


class Edit(BaseModel):
    action: Literal["edit", "pause", "resume"]
    target: Price | None = None
    acknowledge: bool = False


class Article(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    source: str = Field(min_length=1, max_length=120)
    url: HttpUrl
    published: AwareDatetime
    verified_listing_ids: list[int] = Field(default_factory=list, max_length=100)


def owner(request: Request, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    account = getattr(request.state, "atlas_account", None)
    profile = request.headers.get("x-atlas-profile")
    if profile and profile != (account or "owner"):
        raise HTTPException(409, "Atlas account changed. Refresh this tab.")
    if account and account != "owner":
        return sha256(("atlas-account:" + account).encode()).hexdigest()
    token = request.cookies.get("atlas_notification_profile", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        token = secrets.token_urlsafe(32)
        response.set_cookie("atlas_notification_profile", token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=31536000)
    return sha256(token.encode()).hexdigest()


Owner = Annotated[str, Depends(owner)]


def locked(session):
    session.execute(text("BEGIN IMMEDIATE"))


def profile(session, user):
    result = session.get(Profile, user)
    if result is None:
        result = Profile(id=user)
        session.add(result)
        session.flush()
    return result


def listing_info(session, listing_id):
    listing = session.get(Listing, listing_id)
    if not listing:
        raise HTTPException(404, "Imported listing unavailable.")
    member = session.scalar(select(Member).join(Source).where(Member.listing_id == listing_id)
                            .order_by(Source.day.desc(), Source.id.desc()).limit(1))
    return dict(id=listing.id, symbol=member.symbol if member else listing.key,
                company=member.company if member else listing.key, exchange=listing.exchange,
                key=listing.key, isin=listing.isin, segment=member.segment if member else "", status="imported")


def hours(exchange, day):
    try:
        schedule = scheduled_session(day, read_calendar(exchange, day.year))
        if schedule:
            return tuple(datetime.combine(day, value, tzinfo=IST) for value in schedule[1:])
    except (OSError, ValueError, TypeError):
        log.warning("Cash-equity schedule unavailable for %s on %s", exchange, day)
    return None


def observations(session, listing, mode, now):
    now = now.astimezone(IST)
    if mode == "intraday":
        window = hours(listing["exchange"], now.date())
        if not window:
            return []
        opening, closing = window
        lower, upper = max(opening, now - FRESH), min(now, closing)
        return [(row.timestamp, row.close) for row in session.scalars(select(IntradayBar)
                .where(IntradayBar.listing_id == listing["id"], IntradayBar.timestamp > opening.isoformat(),
                       IntradayBar.timestamp >= lower.isoformat(), IntradayBar.timestamp <= upper.isoformat(),
                       IntradayBar.interval.in_((1, 5))).order_by(IntradayBar.timestamp))]
    for offset in range(10):
        day = now.date() - timedelta(days=offset)
        try:
            schedule = scheduled_session(day, read_calendar(listing["exchange"], day.year))
        except (OSError, ValueError, TypeError):
            return []
        if schedule is None:
            return []
        if schedule:
            closing = datetime.combine(day, schedule[2], tzinfo=IST)
            if closing <= now:
                row = session.get(Quote, (listing["id"], day.isoformat()))
                return [(closing.isoformat(), row.close)] if row else []
    return []


def eligible(session, listing, now):
    intraday = observations(session, listing, "intraday", now)
    daily = observations(session, listing, "eod", now)
    window = hours(listing["exchange"], now.date())
    today = bool(intraday and window and now < window[1])
    return today, intraday[-1] if intraday else None, daily[-1] if daily else None, window


def matches(side, price, target):
    return Decimal(price) <= Decimal(target) if side == "buy" else Decimal(price) >= Decimal(target)


def expire(alert, now):
    if alert.state in ("Active", "Paused") and alert.expires and alert.expires <= now.isoformat():
        alert.state = "Expired"


def evaluate(session, now):
    now = now.astimezone(IST)
    locked(session)
    cached = {}
    rows = session.scalars(select(Alert).where(Alert.state.in_(("Active", "Paused")))).all()
    for alert in rows:
        expire(alert, now)
        if alert.state != "Active":
            continue
        key = (alert.listing_id, alert.mode)
        if key not in cached:
            cached[key] = observations(session, listing_info(session, alert.listing_id), alert.mode, now)
        for stamp, value in cached[key]:
            if stamp <= alert.cursor:
                continue
            alert.cursor = stamp
            if matches(alert.side, value, alert.target):
                session.add(Trigger(id=alert.id, owner=alert.owner, listing_id=alert.listing_id,
                                    side=alert.side, target=alert.target, price=value, quote_at=stamp,
                                    mode=alert.mode, published=now.isoformat()))
                alert.state = "Triggered"
                break
    session.commit()


def read_articles():
    path = os.environ.get("ATLAS_AUTHORIZED_NEWS_FILE")
    if not path:
        return None
    with Path(path).open("rb") as source:
        payload = source.read(4_000_001)
    if len(payload) > 4_000_000:
        raise ValueError("Authorized headline file exceeds the size limit.")
    return TypeAdapter(list[Article]).validate_json(payload)


def append_headlines(session, articles, now, *, indexed=False, announcement=False, previous_sync=None):
    for article in articles:
        timestamp = article.published.astimezone(IST)
        url = urlsplit(str(article.url))
        if timestamp > now or url.scheme not in ({"http", "https"} if indexed else {"https"}) or url.username or url.password:
            continue
        link = urlunsplit(url._replace(fragment=""))
        canonical = " ".join(article.title.casefold().split())
        if not canonical:
            continue
        legacy_key = sha256((timestamp.date().isoformat() + "\n" + canonical).encode()).hexdigest()
        publisher = article.source.strip().casefold()
        key = sha256((timestamp.date().isoformat() + "\n" + publisher + "\n" + canonical).encode()).hexdigest()
        legacy = session.get(Headline, legacy_key)
        if (session.get(Headline, key) or (legacy and legacy.source.casefold() == publisher)
                or session.scalar(select(Headline.id).where(Headline.url == link))):
            continue
        verified = [str(item) for item in sorted(set(article.verified_listing_ids)) if session.get(Listing, item)]
        session.add(Headline(id=key, title=article.title.strip(), source=article.source.strip(), url=link,
                             published=timestamp.isoformat(), listings=",".join(verified)))
        if indexed or announcement:
            marker = gdelt.IndexedHeadline if indexed else nse_announcements.AnnouncementHeadline
            session.add(marker(id=key, notify=bool(previous_sync and timestamp > previous_sync)))


def ingest(session, articles, now):
    locked(session)
    append_headlines(session, articles, now)
    session.commit()


def tick():
    now = datetime.now(IST)
    with Session(engine("real")) as session:
        evaluate(session, now)
    try:
        articles = read_articles()
        if articles:
            with Session(engine("real")) as session:
                ingest(session, articles, now)
    except (OSError, ValueError):
        log.warning("Could not ingest the configured authorized news file", exc_info=True)


async def quote_worker():
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.exception("Atlas notification worker could not finish its check")
        await asyncio.sleep(30)


def news_slot(now):
    today = datetime.combine(now.date(), NEWS_TIME, IST)
    return today if now >= today else today - timedelta(days=1)


def news_trading(now):
    for exchange in ("NSE", "BSE"):
        try:
            session = scheduled_session(now.date(), read_calendar(exchange, now.year))
        except (OSError, ValueError):
            continue
        if session and session[1] <= now.time() < session[2]:
            return True
    return False


def gdelt_next_check(status, now):
    slot = news_slot(now)
    if status and status.last_success and datetime.fromisoformat(status.last_success) >= slot:
        if news_trading(now):
            slot = datetime.fromisoformat(status.last_success) + gdelt.INTERVAL
        else:
            slot += timedelta(days=1)
    if status and status.next_attempt:
        slot = max(slot, datetime.fromisoformat(status.next_attempt))
    return max(slot, now)


def refresh_feed(feed_id, fetch, parse, *, indexed=False, announcement=False):
    database = engine("real")
    now = datetime.now(IST)
    # Claim the interval before the network call so parallel workers do not double-fetch.
    with Session(database) as session:
        locked(session)
        status = session.get(gdelt.NewsRefresh, feed_id)
        if indexed and gdelt_next_check(status, now) > now:
            return "No GDELT refresh due."
        if status and status.next_attempt and datetime.fromisoformat(status.next_attempt) > now:
            return "Provider cooldown."
        if status is None:
            status = gdelt.NewsRefresh(id=feed_id)
            session.add(status)
        prior = datetime.fromisoformat(status.last_success) if status.last_success else None
        delay = (datetime.fromisoformat(status.next_attempt) - datetime.fromisoformat(status.last_attempt)
                 if status.error and status.next_attempt and status.last_attempt else gdelt.INTERVAL)
        status.last_attempt = now.isoformat()
        status.next_attempt = (now + gdelt.INTERVAL).isoformat()
        session.commit()

    try:
        payload = fetch()
        with Session(database) as session:
            entries = parse(payload, gdelt.verified_aliases(session), datetime.now(IST))
        articles = []
        for entry in entries:
            try:
                articles.append(Article.model_validate(entry))
            except ValueError:
                continue
    except gdelt.FeedError as error:
        with Session(database) as session:
            locked(session)
            status = session.get(gdelt.NewsRefresh, feed_id)
            status.error = str(error)
            status.next_attempt = (datetime.now(IST) + gdelt.cooldown(error, gdelt.INTERVAL, delay)).isoformat()
            session.commit()
        return str(error)

    with Session(database) as session:
        locked(session)
        append_headlines(session, articles, datetime.now(IST), indexed=indexed, announcement=announcement, previous_sync=prior)
        status = session.get(gdelt.NewsRefresh, feed_id)
        status.error = None
        status.last_success = datetime.now(IST).isoformat()
        session.commit()
    return f"Successful refresh; {len(articles)} eligible headlines."


def refresh_gdelt():
    if gdelt.enabled():
        return refresh_feed(1, gdelt.fetch_article_list, gdelt.parse_articles, indexed=True)
    return "GDELT is disabled."


def refresh_nse_fallback():
    if not nse_announcements.enabled():
        return
    with Session(engine("real")) as session:
        primary = session.get(gdelt.NewsRefresh, 1)
        fallback = not gdelt.enabled() or primary is None or primary.error is not None
    if fallback:
        refresh_feed(2, nse_announcements.fetch_rss, nse_announcements.parse_rss, announcement=True)


async def news_worker():
    while True:
        try:
            await asyncio.to_thread(refresh_gdelt)
            await asyncio.to_thread(refresh_nse_fallback)
        except Exception:
            log.exception("Atlas could not refresh GDELT")
        await asyncio.sleep(60)


async def worker():
    async with asyncio.TaskGroup() as group:
        group.create_task(quote_worker())
        group.create_task(news_worker())


def shown_quote(quote):
    return dict(at=quote[0], price=quote[1]) if quote else None


@router.get("/quote/{listing_id}")
def inspect_quote(listing_id: int, user: Owner):
    with Session(engine("real")) as session:
        listing = listing_info(session, listing_id)
        today, intraday, daily, window = eligible(session, listing, datetime.now(IST))
        latest = session.scalar(select(Quote).where(Quote.listing_id == listing_id).order_by(Quote.day.desc()).limit(1))
        return dict(today=today, intraday=shown_quote(intraday), daily=shown_quote(daily),
                    close=window[1].isoformat() if today else None,
                    last_daily=dict(day=latest.day, price=latest.close) if latest else None)


@router.post("/alerts/{listing_id}")
def create_alerts(listing_id: int, targets: Targets, user: Owner):
    now = datetime.now(IST)
    with Session(engine("real")) as session:
        locked(session)
        listing = listing_info(session, listing_id)
        today, intraday, daily, window = eligible(session, listing, now)
        if targets.expiry == "today" and not today:
            raise HTTPException(422, "Today only requires fresh authorized intraday bars and an open session.")
        selected = [(side, value) for side, value in (("buy", targets.buy), ("sell", targets.sell)) if value is not None]
        if not selected:
            raise HTTPException(422, "Enter at least one threshold.")
        mode = "intraday" if intraday else "eod"
        quote = intraday or daily
        for side, target in selected:
            met = bool(quote and matches(side, quote[1], target))
            if met and not targets.acknowledge:
                raise HTTPException(409, "The latest eligible quote already meets a target. Review and acknowledge before saving.")
            cursor = (datetime.fromisoformat(quote[0]) - timedelta(microseconds=1)).isoformat() if met else (
                quote[0] if quote else "")
            session.add(Alert(id=secrets.token_hex(16), owner=user, listing_id=listing_id, side=side,
                              target=str(target), mode=mode, cursor=cursor,
                              expires=window[1].isoformat() if targets.expiry == "today" else None))
        session.commit()
    return {"saved": len(selected)}


@router.get("/alerts")
def alerts(user: Owner):
    with Session(engine("real")) as session:
        rows = session.scalars(select(Alert).where(Alert.owner == user).order_by(Alert.state, Alert.id)).all()
        return [dict(id=a.id, stock=listing_info(session, a.listing_id), side=a.side, mode=a.mode,
                     target=a.target, state=a.state, expires=a.expires) for a in rows]


def owned_alert(session, user, alert_id):
    row = session.get(Alert, alert_id)
    if not row or row.owner != user:
        raise HTTPException(404, "Alert unavailable.")
    return row


@router.patch("/alerts/{alert_id}")
def update_alert(alert_id: str, edit: Edit, user: Owner):
    with Session(engine("real")) as session:
        locked(session)
        row = owned_alert(session, user, alert_id)
        now = datetime.now(IST)
        expire(row, now)
        if row.state not in ("Active", "Paused"):
            raise HTTPException(409, "Only active or paused alerts can be changed.")
        if edit.action == "pause":
            row.state = "Paused"
        else:
            if edit.action == "edit":
                if edit.target is None:
                    raise HTTPException(422, "Enter a target.")
                row.target = str(edit.target)
            else:
                row.state = "Active"
            samples = observations(session, listing_info(session, row.listing_id), row.mode, now)
            quote = samples[-1] if samples else None
            met = bool(quote and matches(row.side, quote[1], row.target))
            if met and not edit.acknowledge:
                raise HTTPException(409, "The latest eligible quote already meets this target.")
            row.cursor = (datetime.fromisoformat(quote[0]) - timedelta(microseconds=1)).isoformat() if met else (
                quote[0] if quote else "")
        session.commit()
    return {"saved": True}


@router.delete("/alerts/{alert_id}")
def delete_alert(alert_id: str, user: Owner):
    with Session(engine("real")) as session:
        locked(session)
        session.delete(owned_alert(session, user, alert_id))
        session.commit()
    return {"deleted": True}


@router.put("/watchlist")
def watchlist(body: Watchlist, user: Owner):
    with Session(engine("real")) as session:
        locked(session)
        profile(session, user).watchlist = ",".join(str(i) for i in sorted(set(body.ids)) if i > 0)
        session.commit()
    return {"saved": True}


@router.put("/settings")
def settings(body: Settings, user: Owner):
    with Session(engine("real")) as session:
        locked(session)
        prefs = profile(session, user)
        prefs.news, prefs.digest = body.news, body.digest
        session.commit()
    return {"saved": True}


def articles_for(session, *, watchlist=None, through=None, inbox=False):
    query = select(Headline).order_by(Headline.published.desc())
    if through:
        query = query.where(Headline.published <= through.isoformat())
    if inbox:
        silent = select(gdelt.IndexedHeadline.id).where(gdelt.IndexedHeadline.notify.is_(False))
        silent_rss = select(nse_announcements.AnnouncementHeadline.id).where(
            nse_announcements.AnnouncementHeadline.notify.is_(False))
        query = query.where(Headline.id.not_in(silent), Headline.id.not_in(silent_rss))
    return [row for row in session.scalars(query) if watchlist is None or watchlist.intersection(row.listings.split(","))]


def article_info(session, row):
    return dict(id="news:" + row.id, kind="news", title=row.title, source=row.source, url=row.url, timestamp=row.published,
                timestamp_kind="indexed" if session.get(gdelt.IndexedHeadline, row.id) else "published",
                stocks=[listing_info(session, int(item)) for item in row.listings.split(",") if item])


def fallback_status(session):
    if not nse_announcements.enabled():
        return None
    status = session.get(gdelt.NewsRefresh, 2)
    return {"last_refreshed": status.last_success if status else None,
            "refresh_error": status.error if status else None,
            "next_retry": status.next_attempt if status and status.error else None}


@router.get("/news")
def news(user: Owner, watchlist: bool = False, offset: Annotated[int, Field(ge=0)] = 0):
    with Session(engine("real")) as session:
        prefs = session.get(Profile, user)
        ids = set((prefs.watchlist if prefs else "").split(",")) - {""} if watchlist else None
        rows = articles_for(session, watchlist=ids)
        status = session.get(gdelt.NewsRefresh, 1)
        active = gdelt.enabled()
        last = status.last_success if status else None
        error = status.error if status and active else None
        now = datetime.now(IST)
        stale = bool(last and active and (error or datetime.fromisoformat(last) < news_slot(now)
                     or (news_trading(now) and now-datetime.fromisoformat(last) > gdelt.INTERVAL*2)))
        return dict(items=[article_info(session, a) for a in rows[offset:offset+50]], total=len(rows),
                    configured=active or nse_announcements.enabled() or bool((path := os.environ.get("ATLAS_AUTHORIZED_NEWS_FILE")) and Path(path).is_file()),
                    gdelt=active, last_refreshed=last, refresh_error=error, stale=stale,
                    next_check=gdelt_next_check(status, now).isoformat() if active else None,
                    next_retry=status.next_attempt if error else None,
                    nse_fallback=fallback_status(session))


def inbox_articles(session, prefs):
    if not prefs or prefs.news == "off":
        return []
    now = datetime.now(IST)
    cutoff = datetime.combine(now.date(), time(18), tzinfo=IST)
    if cutoff > now:
        cutoff -= timedelta(days=1)
    ids = set(prefs.watchlist.split(",")) - {""} if prefs.news == "watchlist" else None
    return articles_for(session, watchlist=ids, through=cutoff if prefs.digest else None, inbox=True)


@router.get("/inbox")
def inbox(user: Owner, offset: Annotated[int, Field(ge=0)] = 0):
    with Session(engine("real")) as session:
        prefs = session.get(Profile, user)
        headlines = inbox_articles(session, prefs)
        triggers = session.scalars(select(Trigger).where(Trigger.owner == user)).all()
        read = set(session.scalars(select(Read.item).where(Read.owner == user)))
        rows = sorted([("news:" + a.id, a) for a in headlines] + [("alert:" + a.id, a) for a in triggers],
                      key=lambda pair: (pair[1].published, pair[0]), reverse=True)
        items = []
        for key, row in rows[offset:offset+50]:
            item = article_info(session, row) if isinstance(row, Headline) else dict(
                id=key, kind="alert", side=row.side, stock=listing_info(session, row.listing_id),
                price=row.price, target=row.target, quote_at=row.quote_at, mode=row.mode, timestamp=row.published)
            items.append(dict(**item, read=key in read))
        return dict(items=items, unread=sum(key not in read for key, _ in rows), total=len(rows),
                    news=prefs.news if prefs else "off", digest=prefs.digest if prefs else False)


@router.put("/read/{item}")
def mark_read(item: str, user: Owner):
    with Session(engine("real")) as session:
        locked(session)
        if item.startswith("alert:"):
            trigger = session.get(Trigger, item[6:])
            valid = trigger and trigger.owner == user
        else:
            valid = any(item == "news:" + row.id for row in inbox_articles(session, session.get(Profile, user)))
        if not valid:
            raise HTTPException(404, "Notification unavailable.")
        if not session.get(Read, (user, item)):
            session.add(Read(owner=user, item=item))
            session.commit()
    return {"read": True}
