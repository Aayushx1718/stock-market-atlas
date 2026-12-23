"""Stateless valuation of a transaction ledger owned by the browser."""
import csv
import io
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from atlas.db import Listing, Member, Quote, Source, engine
from atlas.importer import listing_snapshot

router = APIRouter(prefix="/api/personal")
Dataset = Literal["demo", "real"]
ZERO = Decimal(0)


class Transaction(BaseModel):
    date: date
    exchange: Literal["NSE", "BSE"]
    symbol: str = Field(min_length=1, max_length=48, pattern=r"^[A-Z0-9][A-Z0-9&._-]*$")
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0, le=10**9)
    price: Decimal = Field(gt=0, le=10**10, max_digits=16, decimal_places=6)
    charges: Decimal = Field(ge=0, le=10**10, max_digits=16, decimal_places=6)


class Ledger(BaseModel):
    transactions: list[Transaction] = Field(max_length=10000)


class CsvLedger(Ledger):
    csv_text: str = Field(min_length=1, max_length=2_000_000)


def decimal_text(value):
    return None if value is None else format(value.quantize(Decimal("0.01")), "f")


def current_members(session):
    sources = [listing_snapshot(session, venue) for venue in ("NSE", "BSE")]
    return session.execute(select(Listing, Member).join(Member)
                           .where(Member.source_id.in_([row.id for row in sources if row]))).all()


def newest_quotes(session, ids):
    if not ids:
        return {}
    latest = (select(Quote.day).where(Quote.listing_id == Listing.id)
              .order_by(Quote.day.desc()).limit(1).correlate(Listing).scalar_subquery())
    rows = session.scalars(select(Quote).join(Listing).where(
        Listing.id.in_(ids), Quote.day == latest))
    return {quote.listing_id: quote for quote in rows}


def value_ledger(session, transactions):
    direct, symbols = {}, defaultdict(list)
    for listing, member in current_members(session):
        direct[(listing.exchange, listing.key.upper())] = (listing, member)
        symbols[(listing.exchange, member.symbol.upper())].append((listing, member))
    accounts = {}
    for trade in sorted(transactions, key=lambda trade: trade.date):
        requested = (trade.exchange, trade.symbol)
        aliases = symbols.get(requested, [])
        match = direct.get(requested) or (aliases[0] if len(aliases) == 1 else None)
        if not match and len(aliases) > 1:
            raise HTTPException(422, f"{trade.exchange} {trade.symbol} is ambiguous. Enter its exchange listing code.")
        key = (trade.exchange, match[0].key.upper()) if match else requested
        account = accounts.setdefault(key, {"quantity": 0, "invested": ZERO, "realized": ZERO, "sold_cost": ZERO,
                                             "match": match, "last_trade": trade.date})
        account["last_trade"] = trade.date
        value = trade.price * trade.quantity
        if trade.side == "BUY":
            account["quantity"] += trade.quantity
            account["invested"] += value + trade.charges
        else:
            if trade.quantity > account["quantity"]:
                raise HTTPException(422, f"{trade.date}: {trade.exchange} {trade.symbol} sells more shares than held.")
            removed = account["invested"] if trade.quantity == account["quantity"] else (
                account["invested"] * trade.quantity / account["quantity"])
            account["quantity"] -= trade.quantity
            account["invested"] -= removed
            account["sold_cost"] += removed
            account["realized"] += value - trade.charges - removed
    quotes = newest_quotes(session, {a["match"][0].id for a in accounts.values() if a["match"] and a["quantity"]})
    holdings = []
    priced_value = priced_basis = total_basis = realized = sold_cost = ZERO
    unpriced = priced = 0
    for (venue, symbol), account in sorted(accounts.items()):
        listing, member = account["match"] or (None, None)
        quote = quotes.get(listing.id) if listing else None
        shares = account["quantity"]
        basis = account["invested"]
        market = Decimal(quote.close) * shares if quote and shares else None
        if shares:
            if market is None:
                unpriced += 1
            else:
                priced += 1
                priced_value += market
                priced_basis += basis
        total_basis += basis
        realized += account["realized"]
        sold_cost += account["sold_cost"]
        unrealized = market - basis if market is not None else None
        holdings.append({
            "id": listing.id if listing else None, "exchange": venue, "key": symbol,
            "listing_key": listing.key if listing else None, "isin": listing.isin if listing else None,
            "segment": member.segment if member else None,
            "symbol": member.symbol if member else symbol, "company": member.company if member else symbol,
            "quantity": shares, "average_cost": decimal_text(basis / shares) if shares else None,
            "invested": decimal_text(basis), "market_value": decimal_text(market),
            "realized": decimal_text(account["realized"]),
            "realized_pct": decimal_text(100 * account["realized"] / account["sold_cost"]) if account["sold_cost"] else None,
            "unrealized": decimal_text(unrealized),
            "unrealized_pct": decimal_text(100 * unrealized / basis) if unrealized is not None and basis else None,
            "close": quote.close if quote else None, "quote_day": quote.day if quote else None,
            "quote_precedes_trade": bool(quote and quote.day < account["last_trade"].isoformat()),
            "market_exact": market,
        })
    for row in holdings:
        market = row.pop("market_exact")
        row["allocation"] = decimal_text(market / priced_value * 100) if market is not None and priced_value else None
    return {"holdings": holdings, "summary": {
        "invested": decimal_text(total_basis), "priced_basis": decimal_text(priced_basis),
        "priced_value": decimal_text(priced_value) if priced else None,
        "realized": decimal_text(realized),
        "realized_pct": decimal_text(realized / sold_cost * 100) if sold_cost else None,
        "priced_unrealized": decimal_text(priced_value - priced_basis) if priced else None,
        "priced_unrealized_pct": decimal_text((priced_value - priced_basis) / priced_basis * 100) if priced_basis else None,
        "priced_count": priced, "unpriced_count": unpriced,
    }}


@router.post("/portfolio")
def portfolio(ledger: Ledger, dataset: Dataset = "real"):
    with Session(engine(dataset)) as session:
        return value_ledger(session, ledger.transactions)


@router.post("/portfolio/import")
def import_ledger(ledger: CsvLedger, dataset: Dataset = "real"):
    fields = set(Transaction.model_fields)
    reader = csv.DictReader(io.StringIO(ledger.csv_text.lstrip("\ufeff")), strict=True)
    try:
        if not reader.fieldnames or set(reader.fieldnames) != fields or len(reader.fieldnames) != len(fields):
            raise HTTPException(422, "CSV needs date,exchange,symbol,side,quantity,price,charges headers.")
        added = []
        for row in reader:
            try:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError
                clean = {key: value.strip() for key, value in row.items()}
                for key in ("exchange", "symbol", "side"):
                    clean[key] = clean[key].upper()
                added.append(Transaction.model_validate(clean))
            except (ValidationError, ValueError) as error:
                raise HTTPException(422, f"Invalid transaction on CSV line {reader.line_num}.") from error
            if len(added) + len(ledger.transactions) > 10000:
                raise HTTPException(422, "Ledger limit is 10,000 transactions.")
    except csv.Error as error:
        raise HTTPException(422, f"Invalid CSV near line {reader.line_num}.") from error
    if not added:
        raise HTTPException(422, "CSV has no transactions.")
    with Session(engine(dataset)) as session:
        transactions = ledger.transactions + added
        valuation = value_ledger(session, transactions)
    return {"added": [trade.model_dump(mode="json") for trade in added], **valuation}
