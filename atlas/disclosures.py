"""Manually reviewed public filings and IPO metadata. No upstream requests."""
from __future__ import annotations

import argparse
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas.db import Listing, Quote, Source as QuoteSource, engine
from atlas.research import classifications

router = APIRouter(prefix="/api/disclosures")
IST = timezone(timedelta(hours=5, minutes=30))
ISIN = Annotated[str, Field(pattern=r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")]
Positive = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=4)]
Metric = Annotated[Decimal, Field(max_digits=20, decimal_places=4)]
ShortText = Annotated[str, Field(min_length=1, max_length=800)]
Official = {"nseindia.com", "bseindia.com", "sebi.gov.in", "nsearchives.nseindia.com"}


def checked_url(value, domains):
    parts = urlsplit(value)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443)
            or not any(host == domain or host.endswith("." + domain) for domain in domains)
            or not parts.path.strip("/")):
        raise ValueError("Use the direct HTTPS document or verified reference on an approved host")
    return parts


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Record):
    title: ShortText
    url: ShortText
    published: date
    document: Literal["annual report", "financial results", "exchange filing", "exchange notice", "prospectus", "subscription report", "investor presentation", "shareholding filing", "exchange announcement"]
    page: ShortText | None = None


class Statement(Record):
    end: date
    period: Literal["Annual", "Quarterly"]
    flow_span: Literal["Period only"] = "Period only"
    basis: Literal["Standalone", "Consolidated"]
    source: Source
    revenue: Metric | None = None
    operating_profit: Metric | None = None
    profit: Metric | None = None
    operating_cash_flow: Metric | None = None
    debt: Metric | None = None
    roe_pct: Metric | None = None
    roe_formula: ShortText | None = None
    roce_pct: Metric | None = None
    roce_formula: ShortText | None = None
    assets: Metric | None = None
    liabilities: Metric | None = None
    equity: Metric | None = None
    capital_employed: Metric | None = None
    ebit: Metric | None = None
    investing_cash_flow: Metric | None = None
    financing_cash_flow: Metric | None = None
    eps: Metric | None = None

    @model_validator(mode="after")
    def validate_statement(self):
        if self.source.published < self.end or not any(
            getattr(self, key) is not None for key in
            ("revenue", "operating_profit", "profit", "operating_cash_flow", "debt", "roe_pct",
             "roce_pct", "assets", "liabilities", "equity", "capital_employed", "ebit", "investing_cash_flow", "financing_cash_flow", "eps")
        ):
            raise ValueError("Each statement needs at least one metric and a source published on or after period end")
        return self


class Reviewed(Record):
    verified_on: date
    reuse_basis: ShortText
    issuer_domains: list[str] = Field(default_factory=list, max_length=10)

    def validate_sources(self, sources):
        if self.verified_on > datetime.now(IST).date() or any(
                not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", host) for host in self.issuer_domains):
            raise ValueError("Supply a current or past review date and explicit issuer hostnames")
        for source in sources:
            checked_url(source.url, Official | set(self.issuer_domains))
            if source.published > self.verified_on:
                raise ValueError("A document cannot postdate its verification")


class OwnershipCategory(Record):
    label: ShortText
    percent: Annotated[Decimal, Field(ge=0, le=100, decimal_places=4)]


class Ownership(Record):
    end: date
    source: Source
    categories: list[OwnershipCategory] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def verify(self):
        names = {item.label.strip().casefold() for item in self.categories}
        if (len(names) != len(self.categories) or self.source.published < self.end or
                sum(item.percent for item in self.categories) > Decimal("100.05")):
            raise ValueError("Use unique, nonoverlapping filer categories and a source on or after period end")
        return self


class Company(Reviewed):
    isin: ISIN
    exchange: Literal["NSE", "BSE"]
    key: ShortText
    business: ShortText
    sector: ShortText
    industry: ShortText | None = None
    shareholding: list[Ownership] = Field(default_factory=list, max_length=80)
    activity: Literal["Non-financial", "Bank or financial", "Unclassified"]
    profile_source: Source
    statements: list[Statement] = Field(default_factory=list, max_length=150)
    filings: list[Source] = Field(default_factory=list, max_length=100)
    screener_url: ShortText | None = None

    @model_validator(mode="after")
    def verify(self):
        self.validate_sources([self.profile_source, *self.filings, *(row.source for row in self.statements), *(row.source for row in self.shareholding)])
        keys = [(row.end, row.period, row.basis) for row in self.statements]
        if len(keys) != len(set(keys)):
            raise ValueError("Duplicate statement period and basis")
        if len({row.end for row in self.shareholding}) != len(self.shareholding):
            raise ValueError("Duplicate shareholding date")
        if self.screener_url:
            path = unquote(checked_url(self.screener_url, {"screener.in"}).path).split("/")
            if len(path) < 3 or path[1] != "company" or path[2].upper() != self.key.upper():
                raise ValueError("Screener reference must match the reviewed exchange identifier")
        return self


class ProspectusPoint(Record):
    summary: ShortText
    page: ShortText


class Subscription(Record):
    multiple: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=4)]
    as_of: datetime
    source: Source


class Issue(Reviewed):
    id: Annotated[str, Field(pattern=r"^[A-Z0-9-]{3,80}$")]
    name: ShortText
    segment: Literal["Mainboard", "SME"]
    prospectus: Source
    notice: Source | None = None
    open_date: date | None = None
    close_date: date | None = None
    allotment_date: date | None = None
    listing_date: date | None = None
    issue_size_crore: Positive | None = None
    price_low: Positive | None = None
    price_high: Positive | None = None
    lot_size: Annotated[int, Field(gt=0, le=10**7)] | None = None
    minimum_lots: Annotated[int, Field(gt=0, le=10000)] | None = None
    subscription: Subscription | None = None
    strengths: list[ProspectusPoint] = Field(default_factory=list, max_length=10)
    risks: list[ProspectusPoint] = Field(default_factory=list, max_length=10)
    chittorgarh_url: ShortText | None = None

    @model_validator(mode="after")
    def verify(self):
        sources = [self.prospectus]
        if self.prospectus.document != "prospectus":
            raise ValueError("An issuer prospectus is required")
        if self.notice:
            sources.append(self.notice)
            if self.notice.document != "exchange notice":
                raise ValueError("Confirmed dates require an exchange notice")
            checked_url(self.notice.url, {"nseindia.com", "bseindia.com"})
        dates = [day for day in (self.open_date, self.close_date, self.allotment_date, self.listing_date) if day]
        if bool(self.open_date) != bool(self.close_date) or dates != sorted(dates) or (dates and not self.notice):
            raise ValueError("Supply both opening and closing dates in order, with an exchange notice")
        if self.price_low is not None and self.price_high is not None and self.price_low > self.price_high:
            raise ValueError("Price band is out of order")
        if self.subscription:
            item = self.subscription
            sources.append(item.source)
            if (item.as_of.utcoffset() is None or item.as_of > datetime.now(IST)
                    or item.as_of.astimezone(IST).date() > self.verified_on
                    or item.source.document != "subscription report"):
                raise ValueError("Subscription requires a reviewed report and timestamp with timezone")
        if self.chittorgarh_url:
            parts = checked_url(self.chittorgarh_url, {"chittorgarh.com"})
            if not re.fullmatch(r"/ipo/[^/]+/\d+/?", parts.path):
                raise ValueError("Chittorgarh reference must be a reviewed issue page")
        self.validate_sources(sources)
        return self


class Bundle(Record):
    companies: list[Company] = Field(default_factory=list, max_length=500)
    ipos: list[Issue] = Field(default_factory=list, max_length=500)


def folder():
    return Path(os.environ.get("ATLAS_DATA_DIR", "data")) / "disclosures"


def record_key(record):
    return record.isin if isinstance(record, Company) else record.id


def load_catalog():
    companies, ipos = {}, {}
    for path in sorted(folder().glob("*.json")):
        bundle = Bundle.model_validate_json(path.read_bytes())
        for records, target in ((bundle.companies, companies), (bundle.ipos, ipos)):
            for record in records:
                key = record_key(record)
                previous = target.get(key)
                if previous is None or record.verified_on > previous.verified_on:
                    target[key] = record
                elif record.verified_on == previous.verified_on and record != previous:
                    raise ValueError(f"Conflicting reviewed records for {key} on {record.verified_on}")
    return companies, ipos


def company_coverage(company):
    if company is None:
        return dict(annual=0, quarterly=0, shareholding=0, documents=0)
    documents = [company.profile_source, *company.filings,
                 *(row.source for row in company.statements),
                 *(row.source for row in company.shareholding)]
    return dict(
        annual=len({row.end for row in company.statements if row.period == "Annual"}),
        quarterly=len({row.end for row in company.statements if row.period == "Quarterly"}),
        shareholding=len(company.shareholding),
        documents=len({source.url for source in documents}),
    )


def append_bundle(path):
    bundle = Bundle.model_validate_json(path.read_bytes())
    if not bundle.companies and not bundle.ipos:
        raise ValueError("No records in bundle")
    existing = load_catalog()
    with Session(engine("real")) as session:
        for company in bundle.companies:
            if not session.scalar(select(Listing.id).where(
                Listing.isin == company.isin, Listing.exchange == company.exchange, Listing.key == company.key
            )):
                raise ValueError(f"No exact imported listing for {company.exchange} {company.key} {company.isin}")
    for records, current in zip((bundle.companies, bundle.ipos), existing):
        keys = set()
        for record in records:
            key = record_key(record)
            if key in keys or (key in current and current[key].verified_on == record.verified_on and current[key] != record):
                raise ValueError(f"Duplicate or conflicting reviewed record: {key}")
            if key in current and current[key].verified_on > record.verified_on:
                raise ValueError(f"An already reviewed record is newer: {key}")
            keys.add(key)
    payload = bundle.model_dump_json(indent=2).encode()
    root = folder()
    root.mkdir(parents=True, exist_ok=True)
    output = root / (hashlib.sha256(payload).hexdigest() + ".json")
    if not output.exists():
        with NamedTemporaryFile(dir=root, delete=False) as stream:
            stream.write(payload)
            temporary = Path(stream.name)
        try:
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return output


def evidence(company):
    groups = defaultdict(list)
    for row in company.statements:
        groups[(row.basis, row.period)].append(row)
    result = []
    for (basis, period), rows in groups.items():
        ordered = sorted(rows, key=lambda row: row.end, reverse=True)
        latest = ordered[0]
        previous_year = latest.end.year - 1
        last = date(previous_year, latest.end.month, min(latest.end.day, monthrange(previous_year, latest.end.month)[1]))
        prior = next((row for row in ordered if row.end == last), None)
        if company.activity == "Non-financial" and prior and all(
                row.revenue is not None and row.revenue > 0 and row.operating_profit is not None for row in (latest, prior)):
            before, after = (row.operating_profit * 100 / row.revenue for row in (prior, latest))
            movement = after.quantize(Decimal(".01")) - before.quantize(Decimal(".01"))
            if movement:
                direction = "rose" if movement > 0 else "fell"
                result.append({"tone": "pro" if movement > 0 else "con",
                               "text": f"Operating margin {direction} from {before:.2f}% to {after:.2f}% YoY.",
                               "period": f"{basis} · {period} · {prior.end} → {latest.end}",
                               "sources": [prior.source, latest.source]})
        annual = ordered[:3]
        if period == "Annual" and len(annual) == 3 and all(
                row.end.year == latest.end.year - index and row.end.month == latest.end.month
                and row.operating_cash_flow is not None for index, row in enumerate(annual)
        ) and company.activity == "Non-financial":
            negatives = sum(row.operating_cash_flow < 0 for row in annual)
            if negatives >= 2:
                result.append({"tone": "con", "text": f"Operating cash flow was negative in {negatives} of the last three reported years: " +
                               "; ".join(f"{row.end}: ₹{row.operating_cash_flow:f} crore" for row in reversed(annual)) + ".",
                               "period": f"{basis} · Annual · {annual[-1].end} → {latest.end}",
                               "sources": [row.source for row in reversed(annual)]})
    return result


def catalog_or_error():
    try:
        return load_catalog()
    except (OSError, ValueError) as error:
        raise HTTPException(422, "The local disclosure catalog is invalid. Review the manual imports.") from error


def prior_year(row, rows):
    year = row.end.year - 1
    prior = date(year, row.end.month, min(row.end.day, monthrange(year, row.end.month)[1]))
    return next((item for item in rows if item.end == prior and item.period == row.period and item.basis == row.basis), None)


def metrics(company, row, quote=None):
    prior = prior_year(row, company.statements)
    industrial = company.activity == "Non-financial"
    result = []

    def add(name, value, unit, formula, previous=False, applicable=True, quote_day=None):
        result.append(dict(name=name, value=value if applicable else None, unit=unit, formula=formula,
                           applicable=applicable, period=f"{row.period} · {row.end} · {row.basis}",
                           sources=[row.source, prior.source] if previous and prior else [row.source],
                           quote_day=quote_day))

    def divided(numerator, denominator, factor=1):
        return numerator * factor / denominator if numerator is not None and denominator is not None and denominator > 0 else None

    def average(field):
        if row.period != "Annual" or not prior:
            return None
        first, last = getattr(prior, field), getattr(row, field)
        return (first + last) / 2 if first is not None and last is not None and first > 0 and last > 0 else None

    reported_roe = row.roe_pct is not None and bool(row.roe_formula)
    reported_roce = row.roce_pct is not None and bool(row.roce_formula)
    add("ROE", row.roe_pct if reported_roe else divided(row.profit, average("equity"), 100), "%",
        row.roe_formula if reported_roe else "Annual profit ÷ average opening and closing equity × 100", not reported_roe)
    add("ROCE", row.roce_pct if reported_roce else divided(row.ebit, average("capital_employed"), 100), "%",
        row.roce_formula if reported_roce else "Reported annual EBIT ÷ average opening and closing capital employed × 100",
        not reported_roce, applicable=industrial)
    add("Operating margin", divided(row.operating_profit, row.revenue, 100), "%",
        "Operating profit ÷ revenue × 100", applicable=industrial)
    add("Debt / equity", divided(row.debt, row.equity), "×", "Reported debt ÷ closing equity", applicable=industrial)
    add("EPS", row.eps, "₹ per share", "Reported basic earnings per share")
    eligible_annual = max((item.end for item in company.statements
                           if quote and item.period == "Annual" and item.basis == row.basis
                           and item.source.published.isoformat() <= quote.day), default=None)
    price = Decimal(quote.close) if quote and row.period == "Annual" and row.end == eligible_annual else None
    add("P/E", divided(price, row.eps), "×", "Exchange close ÷ positive reported annual basic EPS",
        quote_day=quote.day if price is not None else None)
    growth = divided(row.revenue - prior.revenue, prior.revenue, 100) if prior and row.revenue is not None and prior.revenue is not None else None
    add("Revenue growth", growth, "%", "(Revenue ÷ prior-year same-period revenue − 1) × 100", True)
    return result


def comparisons(session, company, candidates, listing, quote):
    result = []
    if not company.industry or company.activity == "Unclassified":
        return result
    for peer in candidates:
        if (company.isin == peer.isin or not peer.industry or
                company.industry.strip().casefold() != peer.industry.strip().casefold() or peer.activity != company.activity):
            continue
        peer_quote = session.scalar(select(Quote).join(Listing).where(
            Listing.isin == peer.isin, Listing.exchange == listing.exchange, Quote.day == quote.day
        ).order_by(Listing.id).limit(2)) if quote else None
        # Valuation is comparable only when this is a unique same-exchange quote.
        if peer_quote and session.scalar(select(func.count()).select_from(Listing).where(
            Listing.isin == peer.isin, Listing.exchange == listing.exchange)) != 1:
            peer_quote = None
        for basis in ("Consolidated", "Standalone"):
            annual = {row.end: row for row in peer.statements if row.period == "Annual" and row.basis == basis}
            common = [row for row in company.statements if row.period == "Annual" and row.basis == basis and row.end in annual]
            if not common:
                continue
            row = max(common, key=lambda item: item.end)
            peer_metrics = {item["name"]: item for item in metrics(peer, annual[row.end], peer_quote)}
            pairs = []
            for item in metrics(company, row, quote):
                their = peer_metrics[item["name"]]
                if item["value"] is not None and their["value"] is not None and item["formula"] == their["formula"]:
                    pairs.append(dict(metric=item["name"], company=item, peer=their))
            if pairs:
                result.append(dict(isin=peer.isin, symbol=peer.key, exchange=peer.exchange,
                                   end=row.end, basis=basis, metrics=pairs))
    return result


@router.get("/stock/{listing_id}")
def stock(listing_id: int, dataset: Literal["real", "demo"] = "real"):
    with Session(engine(dataset)) as session:
        listing = session.get(Listing, listing_id)
        if not listing:
            raise HTTPException(404, "Listing not found")
        quote = session.scalar(select(Quote).where(Quote.listing_id == listing.id).order_by(Quote.day.desc()).limit(1))
        metadata = classifications(dataset).get((listing.exchange, listing.key), {})
        companies = catalog_or_error()[0] if dataset == "real" else {}
        company = companies.get(listing.isin)
        return {"company": company, "evidence": evidence(company) if company else [],
                "quote": {"day": quote.day, "open": quote.open, "high": quote.high, "low": quote.low,
                          "close": quote.close, "volume": quote.volume,
                          "file": session.get(QuoteSource, quote.source_id).filename} if quote else None,
                "sector": company.sector if company else metadata.get("sector"),
                "listings": session.scalar(select(func.count()).select_from(Listing)),
                "fundamentals_issuers": sum(bool(item.statements) for item in companies.values()),
                "coverage": company_coverage(company),
                "ratios": {f"{row.basis}:{row.period}:{row.end}": metrics(company, row, quote)
                           for row in company.statements} if company else {},
                "peers": comparisons(session, company, companies.values(), listing, quote) if company else []}


@router.get("/stock/{listing_id}/news")
def company_news(listing_id: int, dataset: Literal["real", "demo"] = "real"):
    from atlas import gdelt, notifications
    with Session(engine(dataset)) as session:
        listing = session.get(Listing, listing_id)
        if not listing:
            raise HTTPException(404, "Listing not found")
        if dataset == "demo":
            return {"items": [], "status": "Unavailable for Demo"}
        ids = {str(listing.id)}
        if listing.isin:
            ids.update(str(value) for value in session.scalars(select(Listing.id).where(Listing.isin == listing.isin)))
        articles = [article for article in notifications.articles_for(session, watchlist=ids)
                    if article.source != "NSE company announcements"][:50]
        feed = session.get(gdelt.NewsRefresh, 1)
        status = ("GDELT refresh unavailable · cached matches may be shown" if gdelt.enabled() and feed and feed.error
                  else "News feed not connected" if not gdelt.enabled() and not os.environ.get("ATLAS_AUTHORIZED_NEWS_FILE")
                  else "No verified company headlines" if not articles else None)
        return {"items": [dict(id=row.id, title=row.title, source=row.source, url=row.url, timestamp=row.published,
                               timestamp_kind="indexed" if session.get(gdelt.IndexedHeadline, row.id) else "published")
                          for row in articles], "status": status}


@router.get("/ipos")
def ipos():
    issues = catalog_or_error()[1]
    today = datetime.now(IST).date()
    horizon = today + timedelta(days=90)
    result = []
    for issue in sorted(issues.values(), key=lambda item: (item.open_date or date.max, item.name)):
        status = ("Dates Not Announced" if not issue.open_date else
                  "Open Now" if issue.open_date <= today <= issue.close_date else
                  "Confirmed in the Next 90 Days" if today < issue.open_date <= horizon else
                  "Other confirmed issues")
        result.append(dict(issue.model_dump(), status=status,
                           minimum_bid=issue.price_high * issue.lot_size * issue.minimum_lots
                           if issue.price_high and issue.lot_size and issue.minimum_lots else None))
    return {"today": today, "issues": result, "verified_issues": len(issues)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, nargs="?")
    parser.add_argument("--coverage", action="store_true", help="Report reviewed company coverage")
    args = parser.parse_args()
    try:
        if args.bundle:
            print("Reviewed disclosure bundle:", append_bundle(args.bundle))
        elif not args.coverage:
            parser.error("Supply a reviewed bundle or --coverage")
        if args.coverage:
            companies, _ = load_catalog()
            counts = {isin: dict(symbol=company.key, **company_coverage(company))
                      for isin, company in sorted(companies.items())}
            print(json.dumps({
                "reviewed_issuers": len(companies),
                "fundamentals_issuers": sum(bool(company.statements) for company in companies.values()),
                "issuers": counts,
            }, indent=2))
    except (OSError, ValueError, ValidationError) as error:
        parser.exit(1, f"Import stopped: {error}\n")
