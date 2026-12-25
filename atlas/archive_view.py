"""Local-only ticker research. No private bars in shared Atlas APIs."""
from contextlib import closing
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
               AND day BETWEEN ? AND ?""",(*key,str(since),str(until)))}
    eligible={d for d in days(exchange) if str(since)<=d<=str(until)}
    bars={d:r for d,r in bars.items() if d in eligible}
    official=0
    conflict=False
    with closing(readonly(root()/"real.sqlite3")) as db:
        for d,o,h,l,c,v,isin,filename in db.execute("""
            SELECT q.day,q.open,q.high,q.low,q.close,q.volume,l.isin,s.filename
            FROM quotes q JOIN listings l ON q.listing_id=l.id JOIN sources s ON s.id=q.source_id
            WHERE l.exchange=? AND l.key=? AND q.day BETWEEN ? AND ?""",
            (exchange,code,str(since),str(until))):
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
    return dict(conflict=conflict,rows=[bars[d] for d in sorted(bars)],originals=official,overlap=n,
                missing=sorted(eligible-bars.keys()),expected=len(eligible))
