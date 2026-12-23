"""Headlines and index timestamps from the public GDELT DOC ArticleList API."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from html import unescape
import os
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column

from atlas.db import Base, Listing, Member
from atlas.importer import listing_snapshot

ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
PARAMETERS = {
    "query": '(Nifty OR Sensex OR NSE OR BSE OR "Indian stock market" OR IPO OR earnings) sourcecountry:india sourcelang:english',
    "mode": "artlist",
    "format": "json",
    "maxrecords": 150,
    "sort": "datedesc",
    "timespan": "3d",
}
INTERVAL = timedelta(minutes=30)
MARKET = re.compile(r"\b(?:stocks?|shares?|markets?|equity|equities|listing|listed|ipo\w*|earnings|quarterly results|sebi|bse|nse|nifty|sensex)\b")
INDIA = re.compile(r"\b(?:india|indian|dalal street|nifty|sensex|nse|bse|sebi|rupees?|rs)\b|₹")
ALIASES = {
    "INE002A01018": ("ril", "reliance industries"),
    "INE467B01029": ("tcs", "tata consultancy services"),
    "INE009A01021": ("infosys",),
    "INE040A01034": ("hdfc bank",),
    "INE090A01021": ("icici bank",),
    "INE062A01020": ("sbi", "state bank of india"),
    "INE075A01022": ("wipro",),
}
SUFFIXES = {"ltd", "limited", "pvt", "private"}
LOW_CONFIDENCE = {"industries", "india", "indian", "holdings", "group", "bank", "finance", "market", "energy"}


class NewsRefresh(Base):
    __tablename__ = "gdelt_news_refresh"
    id: Mapped[int] = mapped_column(primary_key=True)
    last_attempt: Mapped[str | None]
    last_success: Mapped[str | None]
    next_attempt: Mapped[str | None]
    error: Mapped[str | None]


class IndexedHeadline(Base):
    __tablename__ = "gdelt_indexed_headlines"
    id: Mapped[str] = mapped_column(primary_key=True)
    notify: Mapped[bool]


class FeedError(Exception):
    def __init__(self, message, retry=None, *, rate_limited=False):
        super().__init__(message)
        self.retry = retry
        self.rate_limited = rate_limited


def enabled():
    return os.environ.get("ATLAS_GDELT_ENABLED", "1") != "0"


def words(value):
    return tuple(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def verified_aliases(session):
    snapshots = [listing_snapshot(session, exchange) for exchange in ("NSE", "BSE")]
    members = session.execute(select(Listing.id, Listing.isin, Member.company).join(Member)
                              .where(Member.source_id.in_([item.id for item in snapshots if item])))
    aliases = defaultdict(lambda: defaultdict(set))
    for listing_id, isin, company in members:
        identity = isin or f"listing:{listing_id}"
        name = words(company)
        while name and name[-1] in SUFFIXES:
            name = name[:-1]
        if len(name) >= 2 and len("".join(name)) >= 7 and not all(part in LOW_CONFIDENCE for part in name):
            aliases[name][identity].add(listing_id)
        for alias in ALIASES.get(isin, ()):
            aliases[words(alias)][identity].add(listing_id)
    index = defaultdict(list)
    for phrase, identities in aliases.items():
        if len(identities) == 1:
            index[phrase[0]].append((phrase, next(iter(identities.values()))))
    return index


def matched_stocks(title, aliases):
    tokens = words(title)
    matches = set()
    for offset, word in enumerate(tokens):
        for phrase, ids in aliases.get(word, ()):
            if tokens[offset:offset+len(phrase)] == phrase:
                matches.update(ids)
    return sorted(matches)


def parse_articles(payload, aliases, now):
    articles = payload.get("articles") if isinstance(payload, dict) else None
    if not isinstance(articles, list):
        raise FeedError("GDELT returned a JSON response without an ArticleList.")
    records = []
    for item in articles:
        if not isinstance(item, dict):
            continue
        try:
            title = " ".join(unescape(item["title"]).split())
            url = urlsplit(item["url"])
            indexed = datetime.strptime(item["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            publisher = (item.get("domain") or url.hostname or "").strip()
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if (not title or len(title) > 300 or not publisher or len(publisher) > 120 or
                url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password or
                not now - timedelta(days=3) <= indexed <= now):
            continue
        ids = matched_stocks(title, aliases)
        if not MARKET.search(title.casefold()) or not (ids or INDIA.search(title.casefold())):
            continue
        query = urlencode([(key, value) for key, value in parse_qsl(url.query, keep_blank_values=True)
                           if not key.casefold().startswith("utm_") and key.casefold() not in {"fbclid", "gclid"}])
        records.append(dict(title=title, source=publisher, url=urlunsplit(url._replace(query=query, fragment="")),
                            published=indexed, verified_listing_ids=ids[:100]))
    return sorted(records, key=lambda item: item["published"], reverse=True)


def cooldown(error, initial, last_delay):
    if error.retry is not None:
        return max(initial, error.retry)
    if error.rate_limited:
        return min(timedelta(hours=8), max(timedelta(hours=1), last_delay * 2))
    return initial


def fetch_article_list():
    try:
        response = httpx.get(ENDPOINT, params=PARAMETERS, timeout=15)
    except httpx.ProxyError as error:
        # The proxy can reject CONNECT before any request reaches GDELT.
        match = re.search(r"\b([45]\d\d)\b", str(error))
        status = f" HTTP {match[1]}" if match else ""
        raise FeedError(f"Outbound proxy rejected access to api.gdeltproject.org{status}.") from error
    except httpx.TimeoutException as error:
        raise FeedError("GDELT ArticleList timed out.") from error
    except httpx.RequestError as error:
        raise FeedError("Could not connect to api.gdeltproject.org.") from error
    if response.status_code != 200:
        retry = response.headers.get("retry-after", "")
        delay = None
        if retry.isdigit():
            delay = timedelta(seconds=int(retry)) if len(retry) <= 12 else None
        elif retry:
            from email.utils import parsedate_to_datetime
            try:
                delay = parsedate_to_datetime(retry) - datetime.now(timezone.utc)
            except (TypeError, ValueError, OverflowError):
                pass
        raise FeedError(f"GDELT ArticleList returned HTTP {response.status_code}.", delay,
                        rate_limited=response.status_code == 429)
    try:
        return response.json()
    except ValueError as error:
        raise FeedError("GDELT ArticleList did not return JSON.") from error
