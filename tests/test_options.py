from datetime import date, datetime
from pathlib import Path
import json
import secrets

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session
from sqlalchemy import select

from atlas import auth, actions, readers, gdelt, timeline, research
from atlas.api import app
from atlas.db import engine, Listing, Quote
from atlas.identifiers import as_of, OLD, NEW
from atlas.importer import import_file
from atlas.market_calendar import IST


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ATLAS_GDELT_ENABLED", "0")
    engine.cache_clear()
    demo = Path("fixtures/demo")
    import_file(demo/"nse-master.csv", kind="master", day="2026-10-01", exchange="NSE")
    for day, price, volume in [("2026-12-01", 2000, 20), ("2026-12-02", 100, 400)]:
        p = tmp_path/(day+".csv")
        p.write_text(f"key,date,open,high,low,close,volume\nASHA,{day},{price},{price},{price},{price},{volume}\n")
        import_file(p,kind="daily",day=day,exchange="NSE")
    yield tmp_path
    engine.cache_clear()


def test_event_integrity(workspace):
    p = workspace/"events.json"
    entries = [dict(key="ASHA", isin="INX000000014", exchange="NSE", kind=k, title="Test "+k,
                    url="https://www.nseindia.com/test/"+k, ex="2026-12-02",
                    published="2026-11-28T10:30:00+05:30", factor=f)
               for k,f in [("bonus",4),("split",5),("dividend",1)]]
    p.write_text(json.dumps(entries))
    with Session(engine("real")) as db:
        listing = db.scalar(select(Listing).filter_by(key="ASHA"))
        assert actions.ingest(db,p,True)==3
        assert actions.ingest(db,p,True)==0
        entries[0]["factor"]=2
        p.write_text(json.dumps(entries))
        with pytest.raises(ValueError):
            actions.ingest(db,p,True)
        assert float(db.get(Quote,(listing.id,"2026-12-01")).close)==2000
        ident=listing.id
    day=date(2026,12,2)
    raw=timeline.history(ident,as_of=day)
    adjusted=timeline.history(ident,as_of=day,adjusted=True)
    assert raw["change"]==-95 and adjusted["change"]==0
    assert adjusted["rows"][0]["volume"]==400 and adjusted["rows"][1]["volume"]==400
    assert len(adjusted["events"])==3
    assert float(timeline.history(ident,as_of=date(2026,12,1),adjusted=True)["rows"][0]["close"])==2000
    assert research.stock_history(ident,"real",day,adjusted=True)["bars"][0]["high"]==100
    result=research.waterfall(dataset="real",daily_view="period",since=date(2026,12,1),day=day,
                              focus=ident,paged=True,exchange="NSE")
    assert [t["value"] for t in result["focus_trace"]]==[0,0]
    item=next(i for i in result["items"] if i["id"]==ident)
    assert item["change"]==0 and float(item["volume"])==800


def test_bosch_identity():
    for venue,key in [("NSE","BOSCHLTD"),("BSE","500530")]:
        assert as_of(venue,key,OLD,"2026-12-23")==NEW
        assert as_of(venue,key,NEW,"2026-12-22")==OLD
        assert as_of(venue,"other",OLD,"2026-12-23")==OLD
        events=actions.index("2026-12-23")[venue,key,OLD]
        assert actions.factor(events,"2026-12-22")==20
        assert actions.factor(events,"2026-12-23")==1


def test_account_preferences_and_security(workspace):
    password=secrets.token_urlsafe(22)
    auth.setup("owner@example.invalid",password)
    c=TestClient(app,base_url="https://localhost",headers={"x-atlas-auth":"1"})
    assert c.get("/api/options").status_code==401
    assert c.post("/api/auth/login",json=dict(email="owner@example.invalid",password=password)).is_success
    assert c.post("/api/options",json=dict(theme="light",name="Test",chart="Area")).is_success
    assert c.get("/api/options").json()["preferences"]["name"]=="Test"
    assert "light" in c.get("/atlas-defaults.js").text
    assert c.post("/api/options",json={"theme":"bad"}).status_code==422
    member=TestClient(app,base_url="https://localhost",headers={"x-atlas-auth":"1"})
    assert member.post("/api/auth/signup",json=dict(email="reader@example.invalid",password=password)).is_success
    assert member.get("/api/options").json()["preferences"]["name"]==""
    assert member.post("/api/options",json={"mint":True}).status_code==403
    replacement=secrets.token_urlsafe(20)
    assert c.post("/api/options/password",json=dict(current="invalid",replacement=replacement)).status_code==403
    assert c.post("/api/options/password",json=dict(current=password,replacement=replacement)).is_success
    assert c.get("/api/options").status_code==401
    assert member.get("/api/options").is_success
    assert c.post("/api/auth/login",json=dict(email="owner@example.invalid",password=replacement)).is_success
    assert c.get("/api/options").json()["preferences"]["theme"]=="light"


def test_reader_isolation_and_retention(workspace,monkeypatch):
    from atlas.preferences import save, Preferences
    from starlette.requests import Request
    auth.setup("owner@example.invalid",secrets.token_urlsafe(22))
    req=Request(dict(type="http",scheme="http",path="/",query_string=b"",client=("127.0.0.1",22),
                     headers=[(b"host",b"localhost"),(b"x-atlas-auth",b"1")]))
    req.state.atlas_account="owner"
    save(req,Preferences(mint=True))
    payload=b"""<rss><channel><item><title>Asha Consumer Products update</title>
    <link>https://www.livemint.com/test</link><pubDate>Tue, 01 Dec 2026 12:00:00 GMT</pubDate>
    </item></channel></rss>"""
    def fake(channel):
        if channel=="markets":
            raise gdelt.FeedError("HTTP 429",rate_limited=True)
        return payload
    monkeypatch.setattr(readers,"fetch",fake)
    monkeypatch.setattr(readers.n,"refresh_gdelt",lambda:1/0)
    result=readers.run()
    assert result["Mint markets"]=="HTTP 429" and result["Mint companies"]=="Refreshed"
    assert readers.run()["Mint markets"]=="Cooldown"
    with readers.closing(readers.sqlite3.connect(auth.account_path())) as db,db:
        row=readers.cached(db,"companies")
        assert len(row["rows"])==1 and row["rows"][0]["ids"]
        row["next"]=""
        db.execute("UPDATE personal_rss SET body=? WHERE channel='companies'",(json.dumps(row),))
    monkeypatch.setattr(readers,"fetch",lambda name:fake("markets"))
    assert readers.refresh("companies")=="HTTP 429"
    assert readers.archive(req,"test",date(2026,1,1),date(2026,12,24),company="ASHA",offset=0)["count"]==1
    with pytest.raises(gdelt.FeedError):
        readers.parse(b'<!DOCTYPE root><rss/>',{},datetime.now(IST))


def test_archive_import_and_replay(workspace):
    from atlas.news_archive import import_archive
    p=workspace/"metadata.json"
    row=dict(title="Test filing",source="Test",url="https://example.invalid/file",
             published="2026-12-02T10:00:00+05:30",
             listings=[dict(exchange="NSE",key="ASHA",isin="INX000000014")])
    p.write_text(json.dumps([row,row]))
    assert import_archive(p)==1
    assert import_archive(p,True)==1
    assert import_archive(p,True)==0
    row["listings"][0]["isin"]="INX000000022"
    p.write_text(json.dumps([row]))
    with pytest.raises(ValueError):
        import_archive(p,True)
