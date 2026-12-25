"""Synthetic bars only. Never run against an operator's workspace."""
import sqlite3
from datetime import date

import pytest
from starlette.requests import Request
from fastapi import HTTPException
from atlas import archive_view as view, private_history as ph


def owner():
    request=Request(dict(type="http",scheme="http",client=("127.0.0.1",5000),
                         path="/",query_string=b"",headers=[(b"host",b"localhost")]))
    request.state.atlas_account="owner"
    return request


def test_research_only():
    request=owner()
    request.state.atlas_account="test-member"
    with pytest.raises(HTTPException) as err:
        view.guard(request)
    assert err.value.status_code==403
    request=owner()
    request.scope["client"]=("192.0.2.1",5000)
    with pytest.raises(HTTPException):
        view.guard(request)


def test_screen_disagreements():
    key=("TEST","EQ")
    row=(9.,12.,8.,10.,500)
    observations={str(d):("INE000000001",*row) for d in range(6)}
    groups={key:{d:(row,"","sample") for d in observations}}
    assert len(list(ph.screen("NSE",groups,{key:observations},{},False)))==1
    observations["1"]=("INE000000001",*row[:4],501)
    rejected={}
    assert not list(ph.screen("NSE",groups,{key:observations},rejected,False))
    assert rejected[key]=="conflicting_overlap"
    for bad in (0,-1,float('nan'),float('inf'),20):
        with pytest.raises(ValueError):
            ph.values(dict(open=10,high=12,low=8,close=bad,volume=2))


@pytest.mark.parametrize("venue,code,tag",[("NSE","TEST","EQ"),("BSE","500111","TEST")])
def test_private_parquet_replay(tmp_path,monkeypatch,venue,code,tag):
    pa=pytest.importorskip("pyarrow")
    import pyarrow.parquet as pq
    monkeypatch.setenv("ATLAS_DATA_DIR",str(tmp_path))
    identity="INE000000001"
    monkeypatch.setattr(ph,"reference",lambda ex,folder:{(code,tag):{"2026-01-01":(identity,10,12,9,11,55)}})
    bars=[dict(date=date(2026,1,d),symbol="TEST",series="EQ",isin=identity,
               open=10,high=12,low=9,close=11,volume=55) for d in (1,2,3)]
    p=tmp_path/f"{venue.lower()}_2026.parquet"
    pq.write_table(pa.Table.from_pylist(bars),p)
    real=tmp_path/"real.sqlite3"
    with sqlite3.connect(real) as db:
        db.executescript("""CREATE TABLE listings(id,exchange,key,isin);
        CREATE TABLE quotes(listing_id,day,open,high,low,close,volume,source_id);
        CREATE TABLE sources(id,filename);
        INSERT INTO sources VALUES(1,'Original');
        INSERT INTO quotes VALUES(1,'2026-01-01',10,12,9,11.01,55,1);""")
        db.execute("INSERT INTO listings VALUES(1,?,?,?)",(venue,code,identity))
    before=ph.sha(real)
    args=["atlas.private_history",venue,"--tej",str(p)]
    monkeypatch.setattr("sys.argv",args)
    ph.main()
    assert not (tmp_path/ph.DB).exists()
    monkeypatch.setattr("sys.argv",args+["--apply"])
    ph.main()
    ph.main()
    assert ph.sha(real)==before
    assert list(tmp_path.glob("private-2026-before*.sqlite3"))
    data=view.series(owner(),venue,"TejHQ",code,tag)
    assert len(data["rows"])==2 and data["originals"]==1
    assert data["rows"][0][4]==11.01 and data["rows"][1][6]=="TejHQ"
    panel=view.board(owner(),venue,"","",ph.START,ph.END,0)
    assert panel["days"]==["2026-01-01","2026-01-02"]
    assert panel["listings"]==1 and panel["daily"]["2026-01-02"]==1
    assert panel["items"][0]["points"][0]==["2026-01-01",11.01,"Atlas original"]
    day=view.board(owner(),venue,"",code,None,date(2026,1,2),0)
    assert day["items"][0]["points"]==[["2026-01-02",11.0,"TejHQ"]]
    with sqlite3.connect(real) as db:
        db.execute("INSERT INTO quotes VALUES(1,'2026-12-24',10,12,9,11,55,1)")
    latest=view.board(owner(),venue,"","",None,None,0)
    assert latest["last"]=="2026-12-24"
    assert latest["items"][0]["points"]==[["2026-12-24",11.0,"Atlas original"]]
    with sqlite3.connect(real) as db:
        db.execute("DELETE FROM quotes WHERE day='2026-12-24'")
        db.execute("UPDATE quotes SET close=12")
    result=view.series(owner(),venue,"TejHQ",code,tag)
    assert result["conflict"] and len(result["rows"])==1 and result["rows"][0][4]==12

    with pytest.raises(HTTPException) as err:
        view.board(owner(),venue,"","",ph.START,ph.END,0)
    assert err.value.status_code==404
    assert not view.series(owner(),venue,"TejHQ",code,tag,date(2026,1,2),date(2026,1,2))["rows"]
