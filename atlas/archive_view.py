"""Local-only ticker research. No private bars in shared Atlas APIs."""
from contextlib import closing
from functools import lru_cache
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from atlas.identifiers import as_of
from atlas.preferences import personal
from atlas.private_history import DB, START, END, days, match, readonly, root

router = APIRouter()
Exchange = Literal["NSE", "BSE"]


def guard(request):
    if not personal(request):
        raise HTTPException(403, "Local owner only")
    if not (root()/DB).is_file():
        raise HTTPException(404, "Run the private archive importer first.")


@router.get("/private-history")
def page(request: Request):
    if not personal(request):
        raise HTTPException(403, "Use the signed-in owner account on localhost.")
    return FileResponse(Path(__file__).with_name("travel")/"private.html",
                        headers={"Content-Security-Policy":"frame-ancestors 'none'"})


@router.get("/api/private-history")
def search(request: Request, exchange: Exchange, q: str = Query("",max_length=100),
           offset: int = Query(0, ge=0)):
    guard(request)
    with closing(readonly(root()/DB)) as db:
        found=db.execute("""SELECT provider,code,tag,anchor,overlap FROM series WHERE ex=?
            AND instr(upper(code || ' ' || tag || ' ' || anchor),upper(?))>0
            ORDER BY (code=upper(?) OR tag=upper(?)) DESC, code,tag,provider LIMIT 21 OFFSET ?""",
            (exchange,q.strip(),q.strip(),q.strip(),offset)).fetchall()
        count=db.execute("SELECT count(*) FROM series WHERE ex=?",(exchange,)).fetchone()[0]
    return dict(items=found[:20],more=len(found)>20,count=count)


@router.get("/api/private-history/series")
def series(request: Request, exchange: Exchange, provider: str, code: str, tag: str,
           since: date=START, until: date=END):
    guard(request)
    if not START<=since<=until<=END:
        raise HTTPException(422, "Choose dates in the 2026 archive window.")
    key=(exchange,provider,code,tag)
    with closing(readonly(root()/DB)) as db:
        record=db.execute("SELECT anchor,overlap FROM series WHERE ex=? AND provider=? AND code=? AND tag=?",key).fetchone()
        if not record:
            raise HTTPException(404,"Unknown series")
        anchor,n=record
        bars={d:[d,o,h,l,c,v,provider,isin,name] for d,o,h,l,c,v,isin,name in db.execute(
            """SELECT day,o,h,l,c,v,isin,file FROM bars WHERE ex=? AND provider=? AND code=? AND tag=?
               AND day BETWEEN ? AND ?""",(*key,str(START),str(END)))}
    eligible=days(exchange)
    bars={d:r for d,r in bars.items() if d in eligible}
    official=0
    conflict=False
    with closing(readonly(root()/"real.sqlite3")) as db:
        for d,o,h,l,c,v,isin,filename in db.execute("""
            SELECT q.day,q.open,q.high,q.low,q.close,q.volume,l.isin,s.filename
            FROM quotes q JOIN listings l ON q.listing_id=l.id JOIN sources s ON s.id=q.source_id
            WHERE l.exchange=? AND l.key=? AND q.day BETWEEN ? AND ?""",
            (exchange,code,str(START),str(END))):
            if d not in eligible:
                continue
            if not isin or isin!=anchor:
                raise HTTPException(409,"Listing changed. Review the security before combining dates.")
            prices=[float(o),float(h),float(l),float(c),v]
            if d in bars and not match(bars[d][1:6],prices):
                # A later official import can disprove a previously screened series.
                conflict=True
            bars[d]=[d,*prices,"Atlas original",as_of(exchange,code,isin,d),filename]
            official+=1
    if conflict:
        bars={d:r for d,r in bars.items() if r[6]=="Atlas original"}
    eligible={d for d in eligible if str(since)<=d<=str(until)}
    bars={d:r for d,r in bars.items() if d in eligible}
    official=sum(r[6]=="Atlas original" for r in bars.values())
    return dict(conflict=conflict,rows=[bars[d] for d in sorted(bars)],originals=official,overlap=n,
                missing=sorted(eligible-bars.keys()),expected=len(eligible))


def stamp(path):
    if path.exists():
        s=path.stat()
        return s.st_ino,s.st_size,s.st_mtime_ns


@lru_cache(maxsize=6)
def inventory(folder, exchange, opened, revision):
    """Cache only calendar bitsets. Recheck all overlaps after any database change."""
    bits={d:1<<i for i,d in enumerate(opened)}
    masks={}
    with closing(readonly(folder/DB)) as db:
        db.execute("ATTACH DATABASE ? AS direct",((folder/"real.sqlite3").as_uri()+"?mode=ro",))
        db.execute("PRAGMA query_only=ON")
        for provider,code,tag,dates in db.execute("""
            SELECT provider,code,tag,group_concat(day) FROM bars JOIN series USING(ex,provider,code,tag)
            WHERE ex=? GROUP BY provider,code,tag""",(exchange,)):
            masks[provider,code,tag]=sum(bits.get(d,0) for d in dates.split(","))
        bad=set()
        originals={}
        for provider,code,tag,anchor,isin,d,*prices in db.execute("""
            SELECT s.provider,s.code,s.tag,s.anchor,l.isin,q.day,
                   q.open,q.high,q.low,q.close,q.volume,b.o,b.h,b.l,b.c,b.v
            FROM series s JOIN direct.listings l ON l.exchange=s.ex AND l.key=s.code
            JOIN direct.quotes q ON q.listing_id=l.id
            LEFT JOIN bars b ON b.ex=s.ex AND b.provider=s.provider AND b.code=s.code
              AND b.tag=s.tag AND b.day=q.day
            WHERE s.ex=? AND q.day BETWEEN ? AND ?""",(exchange,str(START),str(END))):
            if d not in bits:
                continue
            key=provider,code,tag
            if not isin or isin!=anchor or (prices[5] is not None and not match(list(map(float,prices[:5])),prices[5:])):
                bad.add(key)
                continue
            originals[key]=originals.get(key,0)|bits[d]
    # A direct quote has no series tag. Avoid joining it to multiple series.
    identities=Counter(key[:2] for key in masks)
    return {key:mask|originals.get(key,0) for key,mask in masks.items() if key not in bad and mask and identities[key[:2]]==1}


@router.get("/api/private-history/board")
def board(request: Request, exchange: Exchange, provider: str="", q: str=Query("",max_length=64),
          since: date|None=None, until: date|None=None, offset: int=Query(0,ge=0)):
    guard(request)
    folder=root().resolve()
    opened=tuple(sorted(days(exchange)))
    revision=tuple(stamp(folder/f) for f in (DB,"real.sqlite3","real.sqlite3-wal"))
    index=inventory(folder,exchange,opened,revision)
    providers=sorted({key[0] for key in index})
    if not providers:
        raise HTTPException(404,"No screened series for this exchange. Check the archive apply report.")
    provider=provider or providers[0]
    active={key:m for key,m in index.items() if key[0]==provider}
    mask=0
    for m in active.values():
        mask|=m
    available=[d for i,d in enumerate(opened) if mask>>i&1]
    if not available:
        raise HTTPException(404,"Source unavailable")
    end=str(until or available[-1])
    start=str(since or end)
    if start>end or end>str(END):
        raise HTTPException(422,"Check the selected date range.")
    window=sum(1<<i for i,d in enumerate(opened) if start<=d<=end)
    candidates=[key for key,m in active.items() if window&m]
    found=[key for key in candidates if q.strip().upper() in " ".join(key[1:]).upper()]
    items=[]
    for source,code,tag in found[offset:offset+12]:
        result=series(request,exchange,source,code,tag,max(START,date.fromisoformat(start)),date.fromisoformat(end))
        rows=result["rows"]
        if rows and not result["conflict"]:
            items.append(dict(code=code,tag=tag,originals=result["originals"],
                              points=[[r[0],r[4],r[6]] for r in rows]))
    daily={d:sum((m>>i)&1 for m in active.values()) for i,d in enumerate(opened)}
    return dict(daily=daily,providers=providers,provider=provider,days=available,opened=opened,today=str(END),
                first=start,last=end,total=len(active),listings=len({key[1] for key in candidates}),
                matched=len(found),items=items)


@router.get("/api/private-history/access")
def access(request: Request):
    return {"owner":bool(personal(request)), "ready":bool(personal(request) and (root()/DB).is_file())}
