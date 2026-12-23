"""Optional local reader for the official NSE corporate announcements RSS."""
from datetime import timedelta
from email.utils import parsedate_to_datetime
import os
import re
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx
from sqlalchemy.orm import Mapped, mapped_column

from atlas.db import Base
from atlas.gdelt import FeedError, matched_stocks

SOURCE = "NSE company announcements"
REGISTRY = "https://www.nseindia.in/static/rss-feed"
FEED = "https://nsearchives.nseindia.com/content/RSS/Corporate_announcements.xml"
OFFICIAL = {"www.nseindia.com", "www.nseindia.in", "nsearchives.nseindia.com", "archives.nseindia.com"}
LIMIT = 2_000_000


class AnnouncementHeadline(Base):
    __tablename__ = "nse_rss_headlines"
    id: Mapped[str] = mapped_column(primary_key=True)
    notify: Mapped[bool]


def enabled():
    # Enable only for local reading after checking the exchange's current terms.
    return os.environ.get("ATLAS_NSE_RSS_LOCAL_READER") == "1"


def source_url(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == "https" and parsed.hostname in OFFICIAL and
                not parsed.username and not parsed.password and parsed.port in (None, 443)):
            return urlunsplit(parsed._replace(fragment=""))
    except ValueError:
        pass
    return None


def fetch_rss():
    try:
        with httpx.stream("GET", FEED, headers={"Accept": "application/rss+xml, application/xml, text/xml"},
                          timeout=15) as response:
            if response.status_code != 200:
                retry = response.headers.get("retry-after", "")
                delay = timedelta(seconds=int(retry)) if retry.isdigit() and len(retry) <= 12 else None
                raise FeedError(f"NSE Announcements RSS returned HTTP {response.status_code}.", delay,
                                rate_limited=response.status_code == 429)
            chunks = bytearray()
            for chunk in response.iter_bytes():
                chunks.extend(chunk)
                if len(chunks) > LIMIT:
                    raise FeedError("NSE Announcements RSS exceeded the reader size limit.")
            return bytes(chunks)
    except httpx.ProxyError as error:
        status = re.search(r"\b([45]\d\d)\b", str(error))
        raise FeedError(f"Outbound proxy rejected access to NSE Announcements RSS{f' (HTTP {status[1]})' if status else ''}.") from error
    except httpx.TimeoutException as error:
        raise FeedError("NSE Announcements RSS timed out.") from error
    except httpx.RequestError as error:
        raise FeedError("Could not connect to NSE Announcements RSS.") from error


def parse_rss(payload, aliases, now):
    if len(payload) > LIMIT or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", payload.replace(b"\x00", b""), re.I):
        raise FeedError("NSE Announcements RSS returned unsafe or oversized XML.")
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as error:
        raise FeedError("NSE Announcements did not return RSS XML.") from error
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise FeedError("NSE Announcements did not return an RSS channel.")
    records = []
    for item in channel.findall("item"):
        title = " ".join(item.findtext("title", "").split())
        # A supplied official attachment is preferred when the feed provides one.
        enclosure = item.find("enclosure")
        link = (source_url(enclosure.get("url", "")) if enclosure is not None else None) or source_url(item.findtext("link", "").strip())
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", "").strip())
        except (TypeError, ValueError, OverflowError):
            continue
        if not title or len(title) > 300 or not link or published.utcoffset() is None or published > now:
            continue
        records.append(dict(title=title, source=SOURCE, url=link, published=published,
                            verified_listing_ids=matched_stocks(title, aliases)[:100]))
    if channel.findall("item") and not records:
        raise FeedError("NSE Announcements RSS has no entries with a dated official source link.")
    return sorted(records, key=lambda entry: entry["published"], reverse=True)
