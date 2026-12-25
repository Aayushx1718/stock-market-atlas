"""Operator-reviewed exchange metadata. No writes to quotes or portfolio."""
import argparse
import json
import os
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from atlas.identifiers import BOSCH, OLD, NEW, EX, NOTICE, BSE_NOTICE
from atlas.auto_eod import root
from atlas.db import Listing, engine
from atlas.market_calendar import IST


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    exchange: Literal["NSE", "BSE"]
    key: str
    isin: str = Field(pattern=r"^IN[A-Z0-9]{10}$")
    new_isin: str | None = Field(None, pattern=r"^IN[A-Z0-9]{10}$")
    kind: Literal["split", "bonus", "dividend", "merger", "rights", "symbol", "isin", "filing", "news"]
    published: datetime | date
    ex: date | None = None
    record: date | None = None
    title: str = Field(min_length=2, max_length=320)
    summary: str = Field("", max_length=800)
    url: str
    # New shares outstanding / old shares outstanding, including retained shares.
    factor: Decimal = Field(Decimal(1), gt=0, le=10000, decimal_places=8)

    @model_validator(mode="after")
    def validate_notice(self):
        u = urlsplit(self.url)
        domain = "nseindia" if self.exchange == "NSE" else "bseindia"
        if (u.scheme != "https" or not u.hostname or u.username is not None or
                not any(("." + u.hostname).endswith("." + domain + suffix) for suffix in (".com", ".in"))):
            raise ValueError("Expected official exchange HTTPS URL")
        if self.public_day > datetime.now(IST).date() or (isinstance(self.published, datetime) and (not self.published.tzinfo or self.published > datetime.now(IST))):
            raise ValueError("Supply actual publication timestamp with offset")
        if self.kind in ("bonus", "split"):
            if not self.ex or self.factor == 1 or (self.kind == "bonus" and self.factor < 1):
                raise ValueError("Check effective date and share factor")
        elif self.factor != 1:
            raise ValueError("Only split and bonus adjust prices")
        return self

    @property
    def public_day(self):
        return self.published.astimezone(IST).date() if isinstance(self.published, datetime) else self.published

    @property
    def day(self):
        return (self.ex or self.public_day).isoformat()

    @property
    def identity(self):
        return self.exchange, self.key, self.isin

    @property
    def uid(self):
        return (*self.identity, self.kind, self.day if self.ex else self.url)


def reviewed():
    # Original notices provide a date only. Never assign an invented time.
    for exchange, key in BOSCH.items():
        fields = dict(exchange=exchange, key=key, isin=OLD, new_isin=NEW, ex=EX, record=EX)
        for kind, ratio, title, code in (
            ("split", 5, "Bosch · Face value Rs 10 to Rs 2", "CML78054"),
            ("bonus", 4, "Bosch · Three bonus shares per share", "FAOP78078"),
        ):
            yield Event(**fields, kind=kind, title=title, factor=ratio, published=date(2026,12,18 if exchange == "NSE" else 17),
                        url="https://nsearchives.nseindia.in/content/circulars/" + code + ".pdf"
                        if exchange == "NSE" else BSE_NOTICE)
        yield Event(**fields, kind="isin", title=f"Bosch · {OLD} to {NEW}",
                    published=date(2026,12,21 if exchange == "NSE" else 17), url=NOTICE if exchange == "NSE" else BSE_NOTICE)


def local_events():
    path = root() / "verified-events.json"
    if not path.exists():
        return []
    return [Event.model_validate(row) for row in json.loads(path.read_text("utf8"))]


def load():
    unique = {}
    for event in [*reviewed(), *local_events()]:
        if unique.setdefault(event.uid, event) != event:
            raise ValueError("Conflicting action metadata. Check verified-events.json.")
    return list(unique.values())


def ingest(db, source, apply=False):
    existing = {e.uid: e for e in load()}
    before = len(existing)
    for row in json.loads(Path(source).read_text("utf-8-sig")):
        event = Event.model_validate(row)
        listing = db.scalar(select(Listing).filter_by(exchange=event.exchange, key=event.key))
        if event.new_isin and event.new_isin != event.isin:
            collision = db.scalar(select(Listing).filter_by(exchange=event.exchange, isin=event.new_isin))
            if collision and collision.key != event.key:
                raise ValueError("New ISIN already belongs to another listing")
        if not listing or listing.isin != event.isin:
            raise ValueError("Unresolved exchange/key/ISIN. Review identifier transitions separately.")
        if event.isin == NEW and event.key == BOSCH.get(event.exchange) and event.day == EX and event.kind in ("split", "bonus", "isin"):
            raise ValueError("Bosch transition already reviewed")
        if existing.setdefault(event.uid, event) != event:
            raise ValueError("Conflicting event. Reconcile the original notice first.")
    if apply and len(existing) > before:
        bundled = {e.uid for e in reviewed()}
        with tempfile.NamedTemporaryFile("w", dir=root(), delete=False, encoding="utf8") as tmp:
            json.dump([e.model_dump(mode="json") for e in existing.values() if e.uid not in bundled], tmp, indent=2)
        os.replace(tmp.name, root() / "verified-events.json")
    return len(existing) - before


def index(end):
    result = {}
    for event in load():
        if event.public_day.isoformat() <= str(end) and event.day <= str(end):
            result.setdefault(event.identity, []).append(event)
            if event.new_isin == NEW and event.isin == OLD and event.key == BOSCH.get(event.exchange):
                result.setdefault((event.exchange,event.key,event.new_isin), []).append(event)
    return result


def linked(events, listing):
    return events.get((listing.exchange, listing.key, listing.isin), ())


def factor(events, day):
    value = Decimal(1)
    for event in events:
        if day < event.day:
            value *= event.factor
    return value


def adjust(rows, events):
    for row in rows:
        f = factor(events, row["day"])
        if f != 1:
            for field in ("open", "high", "low", "close"):
                row[field] = float(Decimal(str(row[field])) / f)
            row["volume"] = float(Decimal(row["volume"]) * f)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    parser.add_argument("--apply-reviewed", action="store_true")
    args = parser.parse_args()
    with Session(engine("real")) as session:
        print("Added" if args.apply_reviewed else "Would add", ingest(session, args.file, args.apply_reviewed))
