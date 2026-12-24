"""Check recent gaps. One run uses authorized sources only when explicitly applied."""
import argparse
from contextlib import closing
from datetime import date, datetime, timedelta
import sqlite3
from time import sleep

from atlas.auto_eod import (IST, VENUES, PUBLICATION_DELAY, hours, config_for, root, source_url,
                            inbox_file, download, DownloadError, import_final)
from atlas.market_calendar import schedule_days


def report(start, end, apply=False, now=None, fetch=download, pause=sleep):
    now = now or datetime.now(IST)
    if not start <= end <= now.date() or end-start > timedelta(days=30):
        raise ValueError("Choose at most 31 calendar days through today IST")
    path = root().resolve() / "real.sqlite3"
    if not path.is_file():
        raise ValueError("Check ATLAS_DATA_DIR. Imported database unavailable.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        found = {(ex,d): n for ex,d,n in db.execute("""SELECT l.exchange,q.day,count(*) FROM quotes q
            JOIN listings l ON l.id=q.listing_id WHERE q.day BETWEEN ? AND ? GROUP BY l.exchange,q.day""",
            (start.isoformat(), end.isoformat()))}
        if apply:
            backup = root()/now.strftime("before-catchup-%Y%m%d-%H%M%S-%f.sqlite3")
            with closing(sqlite3.connect(backup)) as target:
                db.backup(target)
            print("Backup", backup)
    missing = 0
    for ex in VENUES:
        config, reason = config_for(ex)
        for day in schedule_days(start, end):
            window = hours(ex, day)
            if window == ():
                continue
            stamp = day.isoformat()
            if (ex, stamp) in found:
                print(ex, stamp, "stored", found[ex,stamp])
                continue
            if not window or now < datetime.combine(day,window[2],IST)+PUBLICATION_DELAY:
                print(ex, stamp, "unknown schedule" if not window else "not yet eligible")
                continue
            if not apply or not config:
                print(ex, stamp, "awaiting verified final" if day==now.date() else "missing locally",reason or "")
                missing += 1
                continue
            try:
                if config.get("inbox"):
                    name, content = inbox_file(ex, day)
                else:
                    url, name = source_url(ex, day, config)
                    pause(2)
                    content = fetch(url, now)
                import_final(ex, stamp, name, content)
                print(ex, stamp, "imported")
            except DownloadError as error:
                missing += 1
                print(ex, stamp, str(error))
                if not error.pending:
                    config, reason = None, "Paused. Check provider access or rate limits before retrying."
            except Exception as error:
                missing += 1
                print(ex, stamp, "validation or storage failure", type(error).__name__)
                config, reason = None, "Paused for file or listing-master review."
    return missing


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    count = report(args.start, args.end, args.apply)
    print(count, "eligible exchange dates without prices")
    raise SystemExit(int(args.apply and count > 0))
