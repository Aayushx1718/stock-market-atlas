"""Inventory up to one year of exchange sessions. Writes prices only with --apply."""
import argparse
import csv
from contextlib import closing
from datetime import date, datetime, timedelta
import hashlib
import json
import sqlite3
from time import sleep
from urllib.parse import urlsplit

from atlas.auto_eod import (IST, VENUES, PUBLICATION_DELAY, config_for, root, source_url,
                            inbox_file, download, DownloadError, import_final)
from atlas.market_calendar import read_calendar, scheduled_session, schedule_days


def inventory(start, end, now):
    if not start <= end <= now.date() or (end - start).days > 365:
        raise ValueError("Choose 1–366 days through today IST")
    path = root().resolve() / "real.sqlite3"
    if not path.is_file():
        raise ValueError("Check ATLAS_DATA_DIR. Imported database unavailable.")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        found = {(ex,d): (n,files) for ex,d,n,files in db.execute("""
            SELECT l.exchange,q.day,count(*),group_concat(distinct s.filename)
            FROM quotes q JOIN listings l ON l.id=q.listing_id JOIN sources s ON s.id=q.source_id
            WHERE q.day BETWEEN ? AND ? GROUP BY l.exchange,q.day""",(start.isoformat(),end.isoformat()))}
    result = []
    for ex in VENUES:
        calendars = {y:read_calendar(ex,y) for y in range(start.year,end.year+1)}
        for day in schedule_days(start,end):
            window = scheduled_session(day,calendars[day.year])
            stamp = day.isoformat()
            n,files = found.get((ex,stamp),(0,""))
            if window == () and not n:
                continue
            if n:
                status = "stored"
            elif window is None:
                status = "unknown"
            elif now < datetime.combine(day,window[2],IST)+PUBLICATION_DELAY:
                status = "not due"
            else:
                status = "pending final" if day==now.date() else "missing"
            result.append(dict(exchange=ex,day=stamp,status=status,quotes=n,source=files))
    return result


def run(start, end, batch=10, apply=False, now=None, fetch=download, pause=sleep):
    now = now or datetime.now(IST)
    if not 1 <= batch <= 25:
        raise ValueError("Batch must be 1–25 per exchange")
    data = inventory(start,end,now)
    missing = {"missing","pending final"}
    if apply:
        path = root().resolve()
        folder = path/"history-checkpoints"
        folder.mkdir(exist_ok=True)
        backup = folder/f"before-{start}-{end}.sqlite3"
        if not backup.exists():
            temp = backup.with_suffix(".partial")
            with closing(sqlite3.connect((path/"real.sqlite3").as_uri()+"?mode=ro",uri=True)) as db, closing(sqlite3.connect(temp)) as target:
                db.backup(target)
            temp.replace(backup)
        for ex in VENUES:
            config,reason = config_for(ex)
            if not config:
                print(ex,reason)
                continue
            checkpoint = folder/f"{ex}-{start}-{end}.json"
            state = json.loads(checkpoint.read_text()) if checkpoint.exists() else {}
            if state.get("retry") and datetime.fromisoformat(state["retry"]) > now:
                print(ex,"Retry after",state["retry"])
                continue
            rows = [r for r in data if r["exchange"]==ex and r["status"] in missing]
            rows.sort(key=lambda r:(r["day"]<=state.get("cursor",""),r["day"]))
            remaining = batch
            for row in rows:
                stamp = row["day"]
                day = date.fromisoformat(stamp)
                try:
                    if config.get("inbox"):
                        try:
                            name, content = inbox_file(ex,day)
                        except DownloadError as error:
                            if error.pending:
                                continue
                            raise
                    else:
                        url,name = source_url(ex,day,config)
                        pause(2)
                        remaining -= 1
                        content = fetch(url,now)
                    if config.get("inbox"):
                        remaining -= 1
                    import_final(ex,stamp,name,content)
                    state[stamp] = dict(file=name, origin="operator inbox" if config.get("inbox") else urlsplit(url).hostname,sha256=hashlib.sha256(content).hexdigest(),
                                        mode="inbox" if config.get("inbox") else "https",checked=now.isoformat())
                    print(ex,stamp,"imported",name)
                except DownloadError as error:
                    print(ex,stamp,str(error))
                    if not error.pending:
                        state["retry"] = (now+max(error.wait or timedelta(),timedelta(minutes=30))).isoformat()
                        remaining = 0
                except Exception as error:
                    print(ex,stamp,"Review source or master:",type(error).__name__)
                    remaining = 0
                state["cursor"] = stamp
                temp = checkpoint.with_suffix(".partial")
                temp.write_text(json.dumps(state,indent=2))
                temp.replace(checkpoint)
                if not remaining:
                    break
        data = inventory(start,end,now)
    for ex in VENUES:
        rows = [r for r in data if r["exchange"]==ex]
        gaps = [r["day"] for r in rows if r["status"] in missing]
        print(ex,"stored sessions",sum(r["status"]=="stored" for r in rows),
              "quotes",sum(r["quotes"] for r in rows),"missing or pending",len(gaps),
              "unknown",sum(r["status"]=="unknown" for r in rows))
        print(", ".join(gaps) or "No eligible gaps")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start",type=date.fromisoformat,required=True)
    parser.add_argument("--end",type=date.fromisoformat,required=True)
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--batch",type=int,default=10)
    parser.add_argument("--csv",help="New inventory file. Existing files are preserved.")
    args = parser.parse_args()
    if args.csv:
        with open(args.csv,"x",encoding="utf-8-sig",newline="") as stream:
            writer = csv.DictWriter(stream,fieldnames=["exchange","day","status","quotes","source"])
            writer.writeheader()
            writer.writerows(run(args.start,args.end,args.batch,args.apply))
    else:
        run(args.start,args.end,args.batch,args.apply)
