"""Opt-in Kite Connect completed minute candles. No order, login or token refresh calls."""
import csv
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
import json
import os
from tempfile import NamedTemporaryFile
import time

import httpx
from sqlalchemy import select, text, insert
from sqlalchemy.orm import Session

from atlas.auto_eod import IST, hours, root, retry_after
from atlas.db import Listing, Member, Source, IntradayBar, engine
from atlas.importer import daily_values

BASE = "https://api.kite.trade"


def store(path, data):
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, path)


def bounds(exchange, now):
    window = hours(exchange, now.date())
    if window:
        return tuple(datetime.combine(now.date(), t, IST) for t in window[1:])


def instruments(client, now):
    cache = root() / f"kite-{now.date()}.json"
    if cache.is_file():
        return json.loads(cache.read_text(encoding="utf-8"))
    response = client.get("/instruments")
    response.raise_for_status()
    result = {}
    for row in csv.DictReader(StringIO(response.text)):
        ex = row["exchange"]
        if ex in ("NSE","BSE") and row["segment"] == ex and row["instrument_type"] == "EQ":
            key = ex + ":" + row["tradingsymbol"]
            result[key] = [row["instrument_token"], row["exchange_token"]] if key not in result else None
    if not result:
        raise ValueError("Missing instrument directory")
    store(cache, result)
    return result


def resolve(db, item, directory, now):
    ex, key, isin = item["exchange"], item["key"], item["isin"]
    if not isin:
        raise ValueError("ISIN required")
    result = db.execute(select(Listing, Member.symbol).join(Member).join(Source, Member.source_id == Source.id)
        .where(Listing.exchange == ex, Listing.key == key, Listing.isin == isin,
               Source.day <= now.date().isoformat()).order_by(Source.day.desc(), Source.id.desc()).limit(1)).first()
    if not result:
        raise ValueError("Unmatched listing")
    listing, symbol = result
    token = directory.get(ex + ":" + symbol)
    if not token or not token[0].isdigit() or (ex == "BSE" and token[1] != key):
        raise ValueError("Instrument directory mismatch")
    return listing.id, token[0]


def persist(db, listing_id, candles, width, now, opening, closing):
    db.execute(text("BEGIN IMMEDIATE"))
    day = now.date().isoformat()
    saved = {bar.timestamp: bar for bar in db.scalars(select(IntradayBar).where(
        IntradayBar.listing_id == listing_id, IntradayBar.day == day))}
    if any(bar.interval != width for bar in saved.values()):
        raise ValueError("Do not mix intervals on a trading day")
    pending = {}
    for candle in candles:
        begin = datetime.fromisoformat(candle[0])
        if begin.utcoffset() is None:
            raise ValueError("Missing timezone")
        begin = begin.astimezone(IST)
        finish = begin + timedelta(minutes=width)
        if begin < opening or begin.second or begin.microsecond or (begin-opening).total_seconds() % (60*width):
            raise ValueError("Misaligned candle")
        if finish > closing or finish > now:
            continue
        fields = ("open", "high", "low", "close", "volume")
        raw = dict(zip(fields, map(str, candle[1:6]), strict=True))
        _, volume = daily_values(raw)
        stamp = finish.isoformat()
        if stamp in saved or stamp in pending:
            existing = vars(saved[stamp]) if stamp in saved else pending[stamp]
            if any(Decimal(str(existing[k])) != Decimal(raw[k]) for k in fields):
                raise ValueError("Conflicting completed bar")
            continue
        pending[stamp] = dict(raw, listing_id=listing_id, timestamp=stamp, day=day, interval=width, volume=volume)
    if pending:
        db.execute(insert(IntradayBar), list(pending.values()))
    return len(pending)


def cycle(client, config, now, pause=time.sleep):
    width = config["interval"]
    items = config["listings"]
    if width not in (1,5) or type(width) is not int or not 1 <= len(items) <= 30:
        raise ValueError("Check interval and subscription count")
    active = []
    for item in items:
        if item["exchange"] not in ("NSE","BSE"):
            raise ValueError("Unsupported exchange")
        window = bounds(item["exchange"], now)
        if window and window[0]+timedelta(minutes=width) <= now < window[1]+timedelta(minutes=15):
            active.append((item, window))
    if not active:
        return dict(state="Outside scheduled collection hours", inserted=0)
    directory = instruments(client, now)
    added = 0
    failures = []
    for item, (opening, closing) in active:
        try:
            with Session(engine("real")) as db:
                listing_id, token = resolve(db, item, directory, now)
            unit = "minute" if width == 1 else "5minute"
            pause(.4)
            response = client.get(f"/instruments/historical/{token}/{unit}", params={
                "from": opening.strftime("%Y-%m-%d %H:%M:%S"),
                "to": min(now, closing).strftime("%Y-%m-%d %H:%M:%S")})
            response.raise_for_status()
            payload = response.json()
            if payload["status"] != "success":
                raise ValueError("Provider response error")
            with Session(engine("real")) as db, db.begin():
                added += persist(db, listing_id, payload["data"]["candles"], width, now, opening, closing)
        except (ValueError, TypeError, KeyError, IndexError, ArithmeticError):
            failures.append(item["exchange"] + ":" + item["key"])
    return dict(state="Check instrument mapping or candles" if failures else "Checked", failed=failures, inserted=added)


def run(now=None, transport=None, pause=time.sleep):
    now = now or datetime.now(IST)
    config_path = root() / "live-bars.json"
    status = root() / "live-bars-status.json"
    if not config_path.is_file() or not (root() / "real.sqlite3").is_file():
        return {"state":"Disabled"}
    prior = json.loads(status.read_text()) if status.exists() else {}
    if prior.get("retry_at") and datetime.fromisoformat(prior["retry_at"]) > now:
        return prior
    wait = None
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        if config.get("authorized") is not True or config.get("provider") != "kite":
            return {"state":"Disabled"}
        key, token = os.getenv("ATLAS_KITE_API_KEY"), os.getenv("ATLAS_KITE_ACCESS_TOKEN")
        if not key or not token:
            result = {"state":"Missing environment credentials"}
        else:
            with httpx.Client(base_url=BASE, headers={"X-Kite-Version":"3","Authorization":f"token {key}:{token}"},
                              transport=transport, follow_redirects=False, timeout=10) as client:
                result = cycle(client, config, now, pause)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        result = {"state":f"HTTP {code}"}
        wait = retry_after(exc.response.headers.get("Retry-After",""), now)
        if code in (401,403):
            wait = timedelta(minutes=15)
    except httpx.RequestError:
        result = {"state":"Connection failed"}
    except Exception:
        result = {"state":"Check configuration, calendar and local storage"}
    if "inserted" not in result:
        attempts = min(6, prior.get("attempts",0)+1)
        result.update(attempts=attempts, retry_at=(now+max(wait or timedelta(),timedelta(seconds=30*2**attempts))).isoformat())
    result["checked"] = now.isoformat()
    store(status, result)
    return result


if __name__ == "__main__":
    result = run()
    print(json.dumps(result))
    raise SystemExit(0 if "inserted" in result and not result.get("failed") else 1)
