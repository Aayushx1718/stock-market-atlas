"""Opt-in private research. Never write vendor data to real.sqlite3."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
from datetime import date, datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
from urllib.request import urlopen

from atlas.auto_eod import root, final_csv, import_final, FINAL, MAX_BYTES
from atlas.db import engine
from atlas.identifiers import as_of
from atlas.market_calendar import IST, read_calendar, scheduled_session, schedule_days

START = date(2026, 1, 1)
END = date(2026, 12, 24)
NSE = "https://raw.githubusercontent.com/floyds1995/Auto-Index-Constituents-Tracker/main/NSE/RawDataOHLCV/"
BSE = "https://github.com/aswinv90/indian-market-historical-data.git"
PIN = "c9df03b57263497ff7125e2aa8f61a7a27e457fb"
SERIES = {"EQ", "BE", "BZ", "SM", "ST"}
PRICES = ("open", "high", "low", "close", "volume")
HASHES = json.loads(Path(__file__).with_name("archive_hashes.json").read_text())
DB = "private-2026.sqlite3"


def days(ex):
    calendar = read_calendar(ex, 2026)
    return {d.isoformat() for d in schedule_days(START, min(END, datetime.now(IST).date()))
            if scheduled_session(d, calendar)}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)


def snapshot(path):
    dest = path.with_name(path.stem+"-before-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f")+".sqlite3")
    with closing(readonly(path)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
        if dst.execute("pragma quick_check").fetchone()[0] != "ok":
            raise ValueError("Backup failed")
    print("Backup", dest)


def download_nse(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for name, expected in HASHES.items():
        file = folder/name
        if not file.exists():
            remote = "parquet/" if name.endswith("parquet") else "csv/2026-12/"
            with urlopen(NSE+remote+name, timeout=60) as response:
                payload = response.read(10_000_001)
            if hashlib.sha256(payload).hexdigest() != expected:
                raise ValueError("Changed archive file: "+name)
            with file.open("xb") as out:
                out.write(payload)
        if sha(file) != expected:
            raise ValueError("Unrecognized file: "+name)
        print("Verified", name, flush=True)


def git(folder, *args):
    return subprocess.check_output(["git", "-C", str(folder), *args], text=True).strip()


def bse_files(folder, fetch):
    if fetch:
        if not folder.exists():
            folder.mkdir(parents=True)
            git(folder,"init","-q")
            git(folder,"remote","add","origin",BSE)
        if git(folder,"remote","get-url","origin") != BSE:
            raise ValueError("Unexpected Git origin")
        if not (folder/"LICENSE").exists():
            git(folder,"sparse-checkout","init","--cone")
            git(folder,"sparse-checkout","set","data/BSE")
            git(folder,"fetch","--depth=1","--filter=blob:none","origin",PIN)
            git(folder,"checkout","--detach",PIN)
    if git(folder,"rev-parse","HEAD") != PIN:
        raise ValueError("BSE archive revision differs from audited commit")
    if git(folder,"status","--porcelain","--","data/BSE","stock_list_bse.csv","LICENSE"):
        raise ValueError("BSE archive has local changes")
    paths = [folder/name for name in git(folder,"ls-tree","-r","--name-only",PIN,"data/BSE").splitlines()
             if name.endswith("_BO.parquet")]
    if len(paths) != 4401 or not (folder/"LICENSE").is_file():
        raise ValueError("Incomplete BSE archive")
    with (folder/"stock_list_bse.csv").open(encoding="utf-8-sig") as stream:
        symbols = defaultdict(set)
        for row in csv.DictReader(stream):
            symbols[row["Tradingsymbol"].strip()].add(row["Security Code"].strip())
    return paths, symbols


def originals(ex, folder, start, end, apply):
    """Exercise the same daily import validation on a sandbox before committing."""
    data = root().resolve()
    database = data/"real.sqlite3"
    if not folder.is_dir() or not START <= start <= end <= END:
        raise ValueError("Check the originals folder or date window")
    expected = days(ex)
    with closing(readonly(database)) as con:
        seen = {d for d, in con.execute("select distinct day from quotes join listings on listings.id=listing_id where exchange=?",(ex,))}
    selected = {}
    for path in folder.iterdir():
        match = FINAL.fullmatch(path.name)
        if not match or match[1].upper()!=ex or not path.is_file():
            continue
        d = datetime.strptime(match[2],"%Y%m%d").date()
        day = d.isoformat()
        if not start<=d<=end or day in seen:
            continue
        if day not in expected or day in selected or path.stat().st_size>MAX_BYTES:
            raise ValueError("Check calendar, size or duplicate file: "+path.name)
        selected[day]=(path,sha(path))
    print(ex,"new original sessions",len(selected),"still absent",sorted(d for d in expected-seen-selected.keys()
                                                                        if str(start)<=d<=str(end)))
    if not selected:
        return
    def run():
        for day,(path,digest) in sorted(selected.items()):
            payload = path.read_bytes()
            if hashlib.sha256(payload).hexdigest()!=digest:
                raise ValueError("File changed during validation")
            import_final(ex,day,path.name,payload)
    previous = os.environ.get("ATLAS_DATA_DIR")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp)/"real.sqlite3"
        with closing(readonly(database)) as src,closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
        try:
            engine.cache_clear()
            os.environ["ATLAS_DATA_DIR"]=tmp
            run()
            with closing(readonly(copy)) as con:
                for day in sorted(selected):
                    n=con.execute("select count(*) from quotes join listings on listings.id=listing_id where exchange=? and day=?",(ex,day)).fetchone()[0]
                    if not n:
                        raise ValueError("No accepted rows for "+day)
                    print("Validated",ex,day,n)
        finally:
            engine("real").dispose()
            engine.cache_clear()
            if previous is None:
                os.environ.pop("ATLAS_DATA_DIR",None)
            else:
                os.environ["ATLAS_DATA_DIR"]=previous
    if apply:
        snapshot(database)
        run()
        print("Originals imported. Each file commits separately.")


def reference(ex, data):
    """Require dated UDiFF symbol, series and ISIN plus an accepted original quote."""
    from atlas.bse_archive import EQUITY_GROUPS
    accepted = {}
    with closing(readonly(data/"real.sqlite3")) as db:
        for key,isin,stamp,o,h,l,c,v in db.execute(
                "select key,isin,day,open,high,low,close,volume from listings join quotes on listings.id=listing_id "
                "where exchange=? and day between ? and ?",(ex,str(START),str(END))):
            accepted[key,stamp]=(as_of(ex,key,isin,stamp),float(o),float(h),float(l),float(c),v)
    verified = defaultdict(dict)
    for path in (data/"raw"/ex.lower()).glob("*"):
        m=FINAL.fullmatch(path.name)
        if not m or m[1].upper()!=ex or not m[2].startswith("2026") or path.stat().st_size>MAX_BYTES:
            continue
        day=datetime.strptime(m[2],"%Y%m%d").date().isoformat()
        raw=final_csv(path.name,path.read_bytes()).decode("utf-8-sig")
        for r in csv.DictReader(io.StringIO(raw)):
            symbol,series=r["TckrSymb"].strip(),r["SctySrs"].strip()
            if (r["TradDt"]!=day or r["Src"]!=ex or r["Sgmt"]!="CM" or r["FinInstrmTp"]!="STK"
                    or series not in (SERIES if ex=="NSE" else EQUITY_GROUPS)):
                continue
            key=symbol if ex=="NSE" else r["FinInstrmId"].strip()
            info=accepted.get((key,day))
            if not info or not (info[0] or "").startswith("INE") or r["ISIN"].strip()!=info[0]:
                continue
            if tuple(float(r[f]) for f in ["OpnPric","HghPric","LwPric","ClsPric","TtlTradgVol"])!=info[1:]:
                continue
            verified[(key,series if ex=="NSE" else symbol)][day]=info
    return verified


def snapshot_rows(payload,ex,day):
    """The documented snapshot date is in the HTTPS URL. Check any echoed fields."""
    body=json.loads(payload)
    records=body.get("data")
    if not isinstance(records,list) or not records:
        raise ValueError("No snapshot observations. Check publication date.")
    for item in [body.get("meta") or {},*records]:
        if not isinstance(item,dict):
            raise ValueError("Invalid snapshot schema")
        for name in ("date","trade_date","trading_date"):
            if name in item and str(item[name])[:10]!=day:
                raise ValueError("Snapshot date mismatch")
        if "exchange" in item and str(item["exchange"]).upper()!=ex:
            raise ValueError("Snapshot exchange mismatch")
    for row in records:
        yield dict(row,date=day)


def fetch_snapshot(ex,stamp,data,apply):
    day=stamp.isoformat()
    if day not in days(ex):
        raise ValueError("Expected a scheduled session in the supported window")
    folder=data/"private-sources"/"TejHQ"
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/f"{ex}-{day}.json"
    digest=path.with_suffix(".sha256")
    url=f"https://api.tejhq.dev/v1/snapshot/{ex.lower()}?date={day}"
    print("TejHQ · private research ·",url)
    if not apply:
        import httpx
        with httpx.stream("GET",url,timeout=30,follow_redirects=False) as response:
            if response.status_code!=200:
                raise ValueError(f"TejHQ returned HTTP {response.status_code}. Stop and respect provider limits.")
            body=bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body)>16_000_000:
                    raise ValueError("Snapshot exceeds size limit")
        list(snapshot_rows(body,ex,day))
        path.write_bytes(body)
        digest.write_text(sha(path),encoding="ascii")
    if not digest.is_file() or not path.is_file() or sha(path)!=digest.read_text(encoding="ascii"):
        raise ValueError("Preview this exact snapshot before applying")
    return stage(ex,"TejHQ",[path],{},data,apply)


def batches(file):
    if file.suffix==".json":
        yield from snapshot_rows(file.read_bytes(),file.stem[:3],file.stem[4:])
        return
    if file.suffix.lower()==".csv":
        with file.open(encoding="utf-8-sig") as stream:
            yield from csv.DictReader(stream)
    else:
        import pyarrow.parquet as pq
        for batch in pq.ParquetFile(file).iter_batches(batch_size=16384,use_threads=False):
            yield from batch.to_pylist()


def values(row):
    o,h,l,c,v=(float(row[k]) for k in PRICES)
    if (not (0<l<=o<=h<1e10 and l<=c<=h) or not 0<=v<2**53 or not v.is_integer()):
        raise ValueError("Invalid prices or volume")
    return o,h,l,c,int(v)


def match(a,b):
    return a[4]==b[4] and all(abs(x-y)<=0.02000001 for x,y in zip(a[:4],b[:4]))


def bse_rows(file):
    import pyarrow.parquet as pq
    import pyarrow.compute as pc
    t=pq.ParquetFile(file).read(columns=["Date","Open","High","Low","Close","Volume","Stock Splits"],use_threads=False)
    yield from t.filter(pc.equal(pc.year(t["Date"]),2026)).to_pylist()


def series_rows(ex, files, symbols, tej, expected, counts, rejected):
    groups=defaultdict(dict)
    by_code=Counter(code for candidates in symbols.values() for code in candidates) if not tej else Counter()
    for file in files:
        bse=ex=="BSE" and not tej
        if bse:
            symbol=file.stem[:-3]
            codes=symbols.get(symbol,set())
            if len(codes)!=1 or by_code[next(iter(codes))]!=1:
                counts["ambiguous_files"]+=1
                continue
            code=next(iter(codes))
        for raw in (bse_rows(file) if bse else batches(file)):
            counts["input"]+=1
            row={k.lower().strip():v for k,v in raw.items()}
            d=row["date"]
            day=(d.date() if isinstance(d,datetime) else date.fromisoformat(str(d))).isoformat()
            if not tej and not bse:
                if not day.startswith(file.stem if file.suffix==".parquet" else datetime.strptime(file.stem,"%Y%m%d").date().isoformat()):
                    raise ValueError("Incorrect file date: "+file.name)
            if ex=="NSE":
                key=(str(row.get("symbol") or "").strip().upper(),str(row.get("series") or "").strip().upper())
                if key[1] not in SERIES:
                    counts["other_series"]+=1
                    continue
            elif bse:
                key=(code,symbol)
            else:
                code=str(row.get("scrip_code") or row.get("security_code") or row.get("code") or row.get("sc_code") or "")
                symbol=str(row.get("symbol") or row.get("scrip_id") or "").strip()
                isin=str(row.get("isin") or "").strip()
                if not code:
                    code=symbols.get((symbol,isin))
                if not code or not re.fullmatch(r"\d{6}",code) or not symbol or not isin:
                    counts["missing_code_symbol_or_isin"]+=1
                    continue
                key=(code,symbol)
            if tej and (not row.get("isin") or not str(row["isin"]).strip()):
                counts["missing_isin"]+=1
                continue
            if tej and day[:4]!="2026":
                raise ValueError("Expected a 2026 yearly export")
            if day not in expected:
                counts["off_calendar_or_outside"]+=1
                continue
            if bse and any(row[k] is None for k in PRICES):
                counts["incomplete_omitted"]+=1
                continue
            if day in groups[key]:
                rejected[key]="duplicate"
                continue
            if bse and row.get("stock splits"):
                rejected[key]="split"
            try:
                bars=values(row)
            except (TypeError,ValueError,OverflowError):
                rejected[key]="invalid"
                continue
            groups[key][day]=(bars,str(row.get("isin") or "").strip(),file.name)
    return groups


def screen(ex, groups, anchors, rejected, tej):
    for key,rows in groups.items():
        if key in rejected:
            continue
        known=anchors.get(key,{})
        isins={v[0] for v in known.values()}
        overlap=rows.keys() & known.keys()
        if len(isins)!=1 or any(ident and ident not in isins for _,ident,_ in rows.values()):
            rejected[key]="unresolved_identity"
        elif len(overlap)<5 and not (tej and all(ident in isins for _,ident,_ in rows.values())):
            rejected[key]="insufficient_overlap"
        elif any(not match(rows[d][0],known[d][1:]) for d in overlap):
            rejected[key]="conflicting_overlap"
        else:
            yield key, next(iter(isins)), len(overlap), rows


def stage(ex, source, files, symbols, data, apply):
    expected=days(ex)
    anchors=reference(ex,data)
    if source=="TejHQ" and files[0].stat().st_size>300_000_000:
        raise ValueError("Unexpected yearly file size")
    if not anchors:
        raise ValueError("No matching dated original files under the active raw folder")
    counts=Counter()
    rejected={}
    tej=source=="TejHQ"
    if tej and ex=="BSE":
        matches=defaultdict(set)
        for (code,symbol),records in anchors.items():
            for record in records.values():
                matches[symbol,record[0]].add(code)
        symbols={pair:next(iter(codes)) for pair,codes in matches.items() if len(codes)==1}
    digests={p.name:sha(p) for p in files}
    if source=="floyds1995" and digests!=HASHES:
        raise ValueError("NSE files do not match the audited set")
    groups=series_rows(ex,files,symbols,tej,expected,counts,rejected)
    if any(sha(p)!=digests[p.name] for p in files):
        raise ValueError("Files changed during reading")
    target=data/DB
    def version():
        if not target.exists():
            return None
        st=target.stat()
        return st.st_ino,st.st_size,st.st_mtime_ns
    previous_state=version()
    accepted_days=set()
    reason=Counter()
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        path=Path(tmp)/DB
        with closing(sqlite3.connect(path)) as out:
            if target.exists():
                with closing(readonly(target)) as old:
                    old.backup(out)
            out.executescript("""
                CREATE TABLE IF NOT EXISTS series(ex TEXT,provider TEXT,code TEXT,tag TEXT,anchor TEXT,
                  overlap INTEGER, PRIMARY KEY(ex,provider,code,tag)) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS bars(ex TEXT,provider TEXT,code TEXT,tag TEXT,day TEXT,
                  o REAL,h REAL,l REAL,c REAL,v INTEGER,isin TEXT,file TEXT,
                  PRIMARY KEY(ex,provider,code,tag,day)) WITHOUT ROWID;
                CREATE TABLE IF NOT EXISTS provenance(ex TEXT,provider TEXT,file TEXT,digest TEXT,
                  PRIMARY KEY(ex,provider,file)) WITHOUT ROWID;
            """)
            for name,digest in digests.items():
                prior=out.execute("SELECT digest FROM provenance WHERE ex=? AND provider=? AND file=?",(ex,source,name)).fetchone()
                if prior and prior[0]!=digest:
                    raise ValueError("Source revision changed. Keep earlier snapshot and reconcile first.")
                out.execute("INSERT OR IGNORE INTO provenance VALUES(?,?,?,?)",(ex,source,name,digest))
            admitted=set()
            for key,anchor,n,rows in screen(ex,groups,anchors,rejected,tej):
                admitted.add(key)
                args=(ex,source,*key)
                prior=out.execute("SELECT anchor FROM series WHERE ex=? AND provider=? AND code=? AND tag=?",args).fetchone()
                if prior and prior[0]!=anchor:
                    raise ValueError("Changed reference identity. Review before importing.")
                if tej and prior:
                    for day,(prices,isin,name) in rows.items():
                        stored=out.execute("SELECT o,h,l,c,v FROM bars WHERE ex=? AND provider=? AND code=? AND tag=? AND day=?",(*args,day)).fetchone()
                        if stored and not match(prices,stored):
                            raise ValueError("Conflicting TejHQ observation. Reconcile before importing.")
                out.execute("INSERT OR REPLACE INTO series VALUES(?,?,?,?,?,?)",(*args,anchor,n))
                counts["series"]+=1
                counts["matched_overlap"]+=n
                accepted_days.update(rows)
                before=out.total_changes
                out.executemany("INSERT OR IGNORE INTO bars VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                                ((*args,day,*ohlcv,isin,name) for day,(ohlcv,isin,name) in rows.items()))
                counts["new_rows"]+=out.total_changes-before
                counts["screened_rows"]+=len(rows)
            # A later original can invalidate a previously admitted ticker. Hide it,
            # retaining all private observations and the prior backup.
            old_keys=set(out.execute("SELECT code,tag FROM series WHERE ex=? AND provider=?",(ex,source)))
            out.executemany("DELETE FROM series WHERE ex=? AND provider=? AND code=? AND tag=?",
                            ((ex,source,*k) for k in (old_keys-admitted if not tej else rejected.keys() & old_keys)))
            reason.update(rejected.values())
            if not counts["series"]:
                raise ValueError(f"No qualified series: {reason}")
            out.commit()
            if out.execute("pragma quick_check").fetchone()[0]!="ok":
                raise ValueError("Archive integrity check failed")
        info=dict(exchange=ex,provider=source,counts=dict(counts),rejected_series=dict(reason),
                  archive_days=len(accepted_days),missing_archive_days=sorted(expected-accepted_days),
                  missing_with_originals=sorted(expected-accepted_days-{d for records in anchors.values() for d in records}),
                  first=min(accepted_days),latest=max(accepted_days))
        print(json.dumps(info,indent=2),flush=True)
        if apply:
            if version()!=previous_state:
                raise ValueError("Archive changed during import. Repeat with one importer running.")
            if target.exists():
                snapshot(target)
            os.replace(path,target)
            report=data/f"private-{ex}-{source}-report.json"
            report.write_text(json.dumps(dict(info,quarantine=[[*key,why] for key,why in rejected.items()]),indent=2),encoding="utf8")
    return info


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exchange",choices=["NSE","BSE"])
    parser.add_argument("--folder",type=Path)
    parser.add_argument("--fetch",action="store_true")
    parser.add_argument("--originals",action="store_true")
    parser.add_argument("--snapshot",type=date.fromisoformat)
    parser.add_argument("--tej",type=Path)
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--start",type=date.fromisoformat,default=START)
    parser.add_argument("--end",type=date.fromisoformat,default=END)
    args=parser.parse_args()
    ex=args.exchange
    data=root().resolve()
    if not (data/"real.sqlite3").is_file():
        parser.error("Existing real.sqlite3 missing. Check ATLAS_DATA_DIR.")
    print("Data directory",data,"Apply" if args.apply else "Preview",flush=True)
    if args.snapshot:
        if args.tej or args.fetch or args.folder or args.originals or args.start!=START or args.end!=END:
            parser.error("Use --snapshot YYYY-MM-DD and optionally --apply only")
        try:
            fetch_snapshot(ex,args.snapshot,data,args.apply)
        except Exception as error:
            parser.error(str(error))
        return
    if args.originals:
        if args.fetch or args.tej:
            parser.error("Original files use --folder only")
        originals(ex,args.folder or data/"eod-inbox"/ex,args.start,args.end,args.apply)
        return
    if args.start!=START or args.end!=END:
        parser.error("Date limits are for originals only")
    try:
        import pyarrow
    except ImportError:
        parser.error("Install pyarrow in the project venv for Parquet only.")
    folder=args.folder or data/"private-sources"/ex
    if args.tej:
        if args.fetch or args.folder or args.tej.name.lower()!=ex.lower()+"_2026.parquet":
            parser.error("Supply only --tej and the exact yearly filename for the chosen venue")
        stage(ex,"TejHQ",[args.tej],{},data,args.apply)
    elif ex=="NSE":
        if args.fetch:
            download_nse(folder)
        stage(ex,"floyds1995",[folder/name for name in HASHES],{},data,args.apply)
    else:
        paths,symbols=bse_files(folder,args.fetch)
        stage(ex,"aswinv90",paths,symbols,data,args.apply)


if __name__=="__main__":
    main()
