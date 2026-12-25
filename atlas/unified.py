"""Ephemeral daily read model for explicitly scoped, loopback owner requests."""
from collections import defaultdict
from contextlib import closing
from functools import lru_cache
import sqlite3
from threading import Lock
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from atlas.archive_view import inventory, stamp
from atlas.db import engine
from atlas.preferences import personal
from atlas.private_history import DB, days, readonly, root
from atlas import actions

_lock = Lock()


def available(request):
    return bool(request and getattr(request.state,"atlas_account",None) and personal(request)
                and (root()/DB).is_file() and (root()/"real.sqlite3").is_file())


def view_engine(request, dataset="real"):
    if dataset!="real" or not request or request.query_params.get("local")!="1" or not available(request):
        return engine(dataset)
    with _lock:
        folder=root().resolve()
        revision=tuple(stamp(folder/f) for f in (DB,"real.sqlite3","real.sqlite3-wal"))
        calendars=tuple((ex,tuple(sorted(days(ex)))) for ex in ("NSE","BSE"))
        restricted=frozenset((e.exchange,e.key) for e in actions.load()
                             if e.kind in ("split","bonus","merger","rights","symbol","isin"))
        return _projection(folder,revision,calendars,restricted)


@lru_cache(maxsize=1)
def _projection(folder,revision,calendars,restricted):
    uri="file:atlas-"+uuid4().hex+"?mode=memory&cache=shared"
    db=sqlite3.connect(uri,uri=True,check_same_thread=False)
    with closing(readonly(folder/"real.sqlite3")) as original:
        original.backup(db)
    db.execute("ATTACH DATABASE ? AS archive",((folder/DB).as_uri()+"?mode=ro",))
    providers={}
    previous={}
    with db:
        db.executescript("""
        CREATE TABLE directory AS SELECT listing_id,source_id FROM (
          SELECT m.listing_id,m.source_id,row_number() OVER(PARTITION BY m.listing_id ORDER BY s.day DESC,s.id DESC) pos
          FROM members m JOIN sources s ON s.id=m.source_id) WHERE pos=1;
        CREATE UNIQUE INDEX directory_listing ON directory(listing_id,source_id);
        CREATE TEMP TABLE allowed(provider,code,tag,PRIMARY KEY(provider,code,tag));
        CREATE TEMP TABLE opened(day PRIMARY KEY);
        """)
        for ex,opened in calendars:
            valid=inventory(folder,ex,opened,revision)
            db.execute("DELETE FROM allowed")
            db.execute("DELETE FROM opened")
            db.executemany("INSERT INTO opened VALUES(?)",[(d,) for d in opened])
            # Keep one provider per date. A material ISIN transition needs dated evidence.
            db.executemany("INSERT INTO allowed VALUES(?,?,?)",
                           [k for k in valid if (ex,k[1]) not in restricted])
            previous[ex]=dict(zip(opened[1:],opened))
            for provider in sorted({k[0] for k in valid},key=lambda p:(p!="TejHQ",p)):
                sid=-1-len(providers)
                providers[sid]=provider
                db.execute("""INSERT INTO sources(id,signature,exchange,kind,day,filename,imported_at,accepted)
                    VALUES(?,?,?,'research','',?,'',0)""",(sid,f"local:{ex}:{provider}",ex,provider))
                db.execute("""INSERT OR IGNORE INTO quotes(listing_id,day,open,high,low,close,volume,source_id)
                    SELECT l.id,b.day,
                    CASE WHEN b.provider='floyds1995' THEN round(b.o,2) ELSE b.o END,
                    CASE WHEN b.provider='floyds1995' THEN round(b.h,2) ELSE b.h END,
                    CASE WHEN b.provider='floyds1995' THEN round(b.l,2) ELSE b.l END,
                    CASE WHEN b.provider='floyds1995' THEN round(b.c,2) ELSE b.c END,b.v,?
                    FROM archive.bars b JOIN allowed a USING(provider,code,tag)
                    JOIN opened d ON b.day=d.day JOIN archive.series s USING(ex,provider,code,tag)
                    JOIN listings l ON l.exchange=b.ex AND l.key=b.code AND l.isin=s.anchor
                    WHERE b.ex=? AND b.provider=? AND (b.isin IS NULL OR b.isin='' OR b.isin=l.isin)
                    AND b.l>0 AND b.o BETWEEN b.l AND b.h AND b.c BETWEEN b.l AND b.h AND b.v>=0""",
                    (sid,ex,provider))
            db.execute("""INSERT OR IGNORE INTO coverage(exchange,day,master_id)
                SELECT ?,q.day,(SELECT master_id FROM coverage WHERE exchange=? ORDER BY day DESC LIMIT 1)
                FROM quotes q JOIN listings l ON l.id=q.listing_id
                WHERE l.exchange=? AND q.source_id<0 GROUP BY q.day""",(ex,ex,ex))
    db.execute("DETACH DATABASE archive")
    counts=defaultdict(lambda:defaultdict(dict))
    for ex,d,sid,n in db.execute("""SELECT l.exchange,q.day,min(q.source_id,0),count(*)
        FROM quotes q JOIN listings l ON l.id=q.listing_id GROUP BY l.exchange,q.day,min(q.source_id,0)"""):
        counts[ex][d][providers.get(sid,"Official")]=n

    def connect(keeper=db):
        # Keeper keeps the in-memory database alive across concurrent readers.
        conn=sqlite3.connect(uri,uri=True,check_same_thread=False)
        conn.execute("PRAGMA query_only=ON")
        return conn
    result=create_engine("sqlite://",creator=connect,poolclass=NullPool)
    result.atlas_sources=providers
    result.atlas_counts=counts
    result.atlas_previous=previous
    return result


def label(session,source_id):
    return getattr(session.bind,"atlas_sources",{}).get(source_id,"Official")
