"""Research based on imported observations and user-provided IPO records."""
import csv
import io
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas.db import Listing, Quote, engine
from atlas.personal import Dataset, current_members
from atlas.research import classifications

router = APIRouter(prefix="/api/investment")


def measures(rows):
    if not rows:
        return {"close": None, "quote_day": None, "turnover": None, "return_20": None,
                "median_turnover": None, "volatility": None, "signals": []}
    latest = rows[0]
    history_return = median = volatility = None
    signals = []
    if len(rows) >= 20:
        median = statistics.median(float(row.close) * row.volume for row in rows[:20])
        if median < 100000:
            signals.append("Low liquidity: median 20-observation turnover below ₹1 lakh")
    if len(rows) >= 21:
        history_return = 100 * (float(latest.close) / float(rows[20].close) - 1)
        changes = [float(left.close) / float(right.close) - 1 for left, right in zip(rows, rows[1:])]
        volatility = 100 * statistics.stdev(changes)
        if volatility >= 3:
            signals.append("High volatility: 20-observation daily standard deviation at least 3%")
    return {"close": float(latest.close), "quote_day": latest.day,
            "turnover": float(latest.close) * latest.volume, "return_20": history_return,
            "median_turnover": median, "volatility": volatility, "signals": signals}


@router.get("/screener")
def screener(dataset: Dataset = "real", q: Annotated[str, Query(max_length=150)] = "", sector: str = "",
             min_price: Annotated[float | None, Query(ge=0, le=1e15)] = None,
             max_price: Annotated[float | None, Query(ge=0, le=1e15)] = None,
             min_turnover: Annotated[float | None, Query(ge=0, le=1e26)] = None,
             min_return: Annotated[float | None, Query(ge=-100, le=1e15)] = None,
             ids: Annotated[str, Query(pattern=r"^(?:[0-9]{1,12}(?:,[0-9]{1,12}){0,3})?$")] = "",
             page: Annotated[int, Query(ge=1)] = 1):
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(422, "Minimum price exceeds maximum price.")
    metadata = classifications(dataset)
    sectors = sorted({row["sector"] for row in metadata.values() if row["sector"]})
    wanted = {int(value) for value in ids.split(",")} if ids else None
    search = q.casefold().strip()
    filters = [("close", min_price, "Close at or above", False), ("close", max_price, "Close at or below", True),
               ("turnover", min_turnover, "Latest turnover at or above", False),
               ("return_20", min_return, "20-observation return at or above", False)]
    rows = []
    with Session(engine(dataset)) as session:
        candidates = []
        for listing, member in current_members(session):
            if wanted is not None and listing.id not in wanted:
                continue
            category = metadata.get((listing.exchange, listing.key), {}).get("sector") or None
            if sector and category != sector:
                continue
            if any(search in (value or "").casefold() for value in (listing.key, listing.isin, member.symbol, member.company)):
                candidates.append((listing, member, category))
        ranked = (select(Quote, func.row_number().over(partition_by=Quote.listing_id,
                                                        order_by=Quote.day.desc()).label("rank"))
                  .where(Quote.volume > 0))
        if wanted is not None:
            ranked = ranked.where(Quote.listing_id.in_(wanted))
        ranked = ranked.subquery()
        observations = defaultdict(list)
        from sqlalchemy.orm import aliased
        quote = aliased(Quote, ranked)
        for bar in session.scalars(select(quote).where(ranked.c.rank <= 21).order_by(quote.day.desc())):
            observations[bar.listing_id].append(bar)
        for listing, member, category in candidates:
            measured = measures(observations[listing.id])
            reasons = [f"Verified sector: {sector}"] if sector else []
            if search:
                reasons.append(f"Matches search: {q.strip()}")
            for field, threshold, label, maximum in filters:
                if threshold is None:
                    continue
                value = measured[field]
                if value is None or (value > threshold if maximum else value < threshold):
                    break
                unit = "%" if field == "return_20" else ""
                money = "" if unit else "₹"
                reasons.append(f"{label} {money}{threshold:,.2f}{unit}")
            else:
                rows.append({"id": listing.id, "exchange": listing.exchange, "key": listing.key, "isin": listing.isin,
                             "symbol": member.symbol, "company": member.company, "segment": member.segment,
                             "status": "matched" if measured["close"] else "not_imported", "sector": category,
                             "fundamentals": None, "why": reasons or ["Included in the supplied listing universe"],
                             **measured})
    rows.sort(key=lambda row: (row["company"].casefold(), row["exchange"], row["id"]))
    return {"total": len(rows), "sectors": sectors, "items": rows[(page-1)*12:page*12]}


class Issue(BaseModel):
    name: str = Field(min_length=1, max_length=140)
    open_date: date
    close_date: date
    listing_date: date | None = None
    price_low: Decimal = Field(gt=0, le=10**9, decimal_places=2)
    price_high: Decimal = Field(gt=0, le=10**9, decimal_places=2)
    lot_size: int = Field(gt=0, le=10**7)
    source_url: str | None = Field(default=None, max_length=1000)

    @field_validator("source_url")
    @classmethod
    def exchange_source(cls, value):
        if not value:
            return None
        parsed = urlparse(value)
        hosts = ("nseindia.com", "bseindia.com", "sebi.gov.in")
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.port not in (None, 443)
                or not any(parsed.hostname == host or parsed.hostname.endswith("." + host) for host in hosts)):
            raise ValueError("Use an HTTPS NSE, BSE or SEBI link.")
        return value

    @model_validator(mode="after")
    def check_ranges(self):
        if (self.close_date < self.open_date or (self.listing_date and self.listing_date <= self.close_date)
                or self.price_high < self.price_low):
            raise ValueError("Dates or price band are out of order.")
        return self


class IpoCsv(BaseModel):
    csv_text: str = Field(min_length=1, max_length=250_000)


@router.post("/ipos/import")
def import_ipos(payload: IpoCsv):
    fields = set(Issue.model_fields)
    reader = csv.DictReader(io.StringIO(payload.csv_text.lstrip("\ufeff")), strict=True)
    try:
        if not reader.fieldnames or set(reader.fieldnames) != fields or len(reader.fieldnames) != len(fields):
            raise HTTPException(422, "Use the eight headers shown on the IPO Tracker.")
        issues, seen = [], set()
        for record in reader:
            try:
                if None in record or any(value is None for value in record.values()):
                    raise ValueError
                cleaned = {key: value.strip() for key, value in record.items()}
                cleaned["listing_date"] = cleaned["listing_date"] or None
                issue = Issue.model_validate(cleaned)
                identity = (issue.name.casefold(), issue.open_date)
                if identity in seen:
                    raise ValueError
                seen.add(identity)
                issues.append(issue)
            except (ValueError, ValidationError) as error:
                raise HTTPException(422, f"Invalid or duplicate IPO on CSV line {reader.line_num}.") from error
    except csv.Error as error:
        raise HTTPException(422, f"Invalid IPO CSV near line {reader.line_num}.") from error
    if not issues:
        raise HTTPException(422, "CSV has no IPO rows.")
    return {"issues": issues, "today": datetime.now(timezone(timedelta(minutes=330))).date()}


MINIMUM_HISTORY = 120


def evaluate_forecast(bars):
    observations = len(bars)
    if observations < MINIMUM_HISTORY:
        return {"available": False, "observations": observations, "minimum": MINIMUM_HISTORY,
                "as_of": bars[-1][0] if bars else None}
    closes = [close for _, close in bars]
    holdout = int(observations * .7)
    level = closes[0]
    smoothed = []
    for close in closes:
        level = .35 * close + .65 * level
        smoothed.append(level)
    estimates = []
    for horizon in (5, 20):
        origins = range(holdout - 1, observations - horizon)
        errors = [closes[index + horizon] - smoothed[index] for index in origins]
        baseline = [abs(closes[index + horizon] - closes[index]) for index in origins]
        residuals = sorted(errors)
        lo = residuals[math.floor(.10 * (len(residuals)-1))]
        hi = residuals[math.ceil(.90 * (len(residuals)-1))]
        estimates.append({"horizon": horizon, "estimate": level, "low": max(0, level + lo),
                          "high": max(0, level + hi), "mae": statistics.mean(map(abs, errors)),
                          "baseline_mae": statistics.mean(baseline), "tests": len(errors)})
    return {"available": True, "observations": observations, "minimum": MINIMUM_HISTORY,
            "as_of": bars[-1][0], "test_start": bars[holdout][0], "estimates": estimates}


@router.get("/forecast/{listing_id}")
def forecast(listing_id: int, dataset: Dataset = "real"):
    with Session(engine(dataset)) as session:
        if not session.get(Listing, listing_id):
            raise HTTPException(404, "Listing not found.")
        bars = [(day, float(close)) for day, close in session.execute(
            select(Quote.day, Quote.close).where(Quote.listing_id == listing_id, Quote.volume > 0)
            .order_by(Quote.day))]
    return evaluate_forecast(bars)
