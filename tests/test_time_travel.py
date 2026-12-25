import csv
from datetime import date, datetime, timedelta
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas import live_bars, timeline
from atlas.api import app
from atlas.catch_up import report
from atlas.db import engine, IntradayBar, Listing, Quote
from atlas.importer import import_file
from atlas.market_calendar import IST
from atlas.notifications import Headline

DEMO = Path(__file__).resolve().parents[1]/"fixtures"/"demo"
NOW = datetime(2026,12,2,9,42,tzinfo=IST)


@pytest.fixture
def sandbox(tmp_path,monkeypatch):
    monkeypatch.setenv("ATLAS_DATA_DIR",str(tmp_path))
    engine.cache_clear()
    for ex in ("NSE","BSE"):
        import_file(DEMO/(ex.lower()+"-master.csv"),kind="master",day="2026-10-01",exchange=ex)
        import_file(DEMO/(ex.lower()+"-daily.csv"),kind="daily",day="2026-12-03",exchange=ex)
    yield tmp_path
    for name in ("demo","real"):
        engine(name).dispose()
    engine.cache_clear()


def asset(ex="NSE"):
    with Session(engine("real")) as db:
        return db.scalar(select(Listing.id).where(Listing.exchange==ex, Listing.isin=="INX000000014"))


def add_history(folder):
    with (DEMO/"history.csv").open() as stream:
        rows = [r for r in csv.DictReader(stream) if r["key"]=="ASHA" and r["exchange"]=="NSE"]
    for r in rows[:3]:
        p=folder/(r["date"]+".csv")
        r.pop("exchange")
        with p.open("w",newline="") as stream:
            out=csv.DictWriter(stream,fieldnames=r.keys())
            out.writeheader()
            out.writerow(r)
        import_file(p,kind="daily",exchange="NSE",day=r["date"])
    return rows[:3]


def test_time_travel_api(sandbox):
    add_history(sandbox)
    with TestClient(app) as client:
        assert client.get("/stock-time-travel").status_code==200
        assert "atlas-nav.js" in client.get("/").text
        matches=client.get("/api/time-travel/search?q=ASHA").json()
        assert {m["exchange"] for m in matches}=={"NSE","BSE"}
        assert len({m["id"] for m in matches})==2
        url=f"/api/time-travel/history/{asset()}"
        for months in [3,6,12,60]:
            data=client.get(url,params=dict(as_of="2026-12-03",months=months)).json()
            assert len(data["rows"])==4
            assert "2026-12-02" in data["gaps"] and "2026-11-29" not in data["gaps"]
            assert data["rows"][0]["day"]=="2026-10-12"
        assert not client.get(url+"?as_of=2026-10-01").json()["rows"]
        assert client.get(url+"?as_of=2099-12-03").status_code==422
        assert client.get(url+"?as_of=2026-12-03&since=2026-12-04").status_code==422
        assert client.get("/api/time-travel/coverage").json()[0]["records"]==9


def test_history_market_statistics_and_gaps(sandbox):
    rows=add_history(sandbox)
    result=timeline.market(date(2021,1,1),date(2026,11,30),"NSE",0,"ASHA")["items"][0]
    assert result["sessions"]==3
    assert result["volume"]==sum(int(r["volume"]) for r in rows)
    assert result["high"]==max(float(r["high"]) for r in rows)
    assert result["low"]==min(float(r["low"]) for r in rows)
    assert result["change"]==timeline.pct(rows[-1]["close"],rows[0]["close"])
    day=date(2026,12,3)
    b=timeline.market(day,day,"BSE",0,"ASHA")["items"][0]
    assert b["change"] is None and b["end"]=="1424.85"
    assert not timeline.market(date(2026,12,1),date(2026,12,2),"BSE",0,"ASHA")["items"]


def test_news_and_review_date_cutoff(sandbox):
    lid=asset()
    with Session(engine("real")) as db,db.begin():
        for i,(day,target) in enumerate([("02",lid),("03",lid),("02",asset("BSE"))]):
            db.add(Headline(id=str(i),url=f"https://example.invalid/{i}",source="Unit test",
                            title="Test only",published=f"2026-12-{day}T11:00:00+05:30",listings=str(target)))
    with TestClient(app) as client:
        result=client.get(f"/api/time-travel/history/{lid}?as_of=2026-12-02").json()
        assert [e["url"] for e in result["events"]]==["https://example.invalid/0"]
        assert not result["facts"]


def configure(folder,monkeypatch,width=5):
    monkeypatch.setenv("ATLAS_KITE_API_KEY","test")
    monkeypatch.setenv("ATLAS_KITE_ACCESS_TOKEN","test")
    (folder/"live-bars.json").write_text(json.dumps(dict(provider="kite",authorized=True,interval=width,
        listings=[dict(exchange=ex,key=key,isin="INX000000014") for ex,key in
                  [("NSE","ASHA"),("BSE","590101")]])))


def feed(request):
    if request.url.path=="/instruments":
        return httpx.Response(200,text="exchange,segment,instrument_type,tradingsymbol,instrument_token,exchange_token\nNSE,NSE,EQ,ASHA,1,1\nBSE,BSE,EQ,ASHA,2,590101")
    ex="NSE" if "/1/" in request.url.path else "BSE"
    width=5 if "5minute" in request.url.path else 1
    bars=[]
    with (DEMO/"intraday.csv").open() as stream:
        for r in csv.DictReader(stream):
            if r["exchange"]!=ex or r["key"] not in ("ASHA","590101"):
                continue
            t=datetime.fromisoformat(r["timestamp"])-timedelta(minutes=width)
            bars.append([t.isoformat(),*[r[k] for k in ("open","high","low","close","volume")]])
    return httpx.Response(200,json=dict(status="success",data=dict(candles=bars)))


@pytest.mark.parametrize("width",[1,5])
def test_completed_only_restart_and_window(sandbox,monkeypatch,width):
    configure(sandbox,monkeypatch,width)
    def run(now):
        return live_bars.run(now,httpx.MockTransport(feed),lambda _:None)
    assert run(NOW.replace(hour=9,minute=15))["inserted"]==0
    assert run(NOW)["inserted"]==3
    assert run(NOW)["inserted"]==0
    with Session(engine("real")) as db:
        listing=db.get(Listing,asset())
        for full,count in [(True,3),(False,1)]:
            result=timeline.session_view(db,listing,NOW.date(),full,NOW)
            assert len(result["rows"])==count
            assert result["rows"][-1]["day"][11:16]=="09:40"
            assert result["baseline"] is None
        assert timeline.session_view(db,listing,NOW.date(),False,NOW+timedelta(hours=1))["status"]=="Stale"
    assert run(NOW.replace(hour=10,minute=2))["inserted"]>0
    with Session(engine("real")) as db:
        assert db.scalar(select(IntradayBar).where(IntradayBar.listing_id==asset("BSE")))
    assert run(NOW.replace(hour=16))["inserted"]==0


def test_feed_timeout_rate_limit_disabled(sandbox,monkeypatch):
    assert live_bars.run(NOW)["state"]=="Disabled"
    configure(sandbox,monkeypatch)
    calls=[]
    def timeout(request):
        calls.append(1)
        raise httpx.ReadTimeout("test")
    for t in [NOW,NOW+timedelta(seconds=30)]:
        assert live_bars.run(t,httpx.MockTransport(timeout))["state"]=="Connection failed"
    assert len(calls)==1
    result=live_bars.run(NOW+timedelta(minutes=1),httpx.MockTransport(
        lambda _:httpx.Response(429,headers={"Retry-After":"600"})))
    assert datetime.fromisoformat(result["retry_at"])==NOW+timedelta(minutes=11)
    assert "Authorization" not in (sandbox/"live-bars-status.json").read_text()


def test_calendar_special_session_and_holiday(sandbox):
    assert not live_bars.bounds("NSE",NOW.replace(day=25))
    assert not live_bars.bounds("BSE",NOW.replace(year=2027,month=10,day=29))
    assert live_bars.bounds("BSE",NOW.replace(month=11,day=8))[0].strftime("%H:%M")=="14:20"


def test_gap_inventory(sandbox,capsys):
    assert report(date(2026,12,8),date(2026,12,24),now=NOW.replace(day=24,hour=19))==26
    text=capsys.readouterr().out
    assert "2026-12-12" not in text and "2026-12-19" not in text
    assert text.count("awaiting verified final")==2


def test_baseline_prior_close_and_market_closed(sandbox):
    rows=add_history(sandbox)
    with Session(engine("real")) as db:
        result=timeline.session_view(db,db.get(Listing,asset()),NOW.date(),False,NOW.replace(hour=16))
        assert result["baseline_day"]==rows[-1]["date"]
        assert result["baseline"]==rows[-1]["close"]
        assert result["status"]=="Market closed"


def test_dated_review_and_ownership(sandbox):
    # A schema-only fixture. No company financials are seeded by the package.
    src=dict(title="Fixture only",url="https://www.nseindia.com/test",published="2026-11-02",document="financial results")
    company=dict(isin="INX000000014",exchange="NSE",key="ASHA",business="Test",sector="Test",
                 activity="Unclassified",verified_on="2026-12-03",reuse_basis="Unit test",profile_source=src,
                 statements=[dict(end="2026-09-30",period="Quarterly",basis="Standalone",source=src,eps=1)],
                 shareholding=[dict(end="2026-09-30",source=src,categories=[dict(label="Test",percent=1)])])
    folder=sandbox/"disclosures"
    folder.mkdir()
    (folder/"test.json").write_text(json.dumps(dict(companies=[company])))
    before=timeline.evidence(asset(),date(2026,10,1),date(2026,12,2))
    assert before==dict(events=[],facts={})
    after=timeline.evidence(asset(),date(2026,10,1),date(2026,12,3))
    assert after["facts"]["ownership"].end==date(2026,9,30)
    assert after["facts"]["reports"][0]["ratios"][0]["name"]=="EPS"
    assert len(after["events"])==1


def test_last_complete_bar_and_conflict(sandbox):
    opening,closing=live_bars.bounds("NSE",NOW)
    bar=["2026-12-02T15:25:00+05:30",1404.2,1405.8,1403.4,1405.0,300]
    lid=asset()
    with Session(engine("real")) as db,db.begin():
        assert live_bars.persist(db,lid,[bar],5,closing,opening,closing)==1
    with pytest.raises(ValueError,match="Conflicting"):
        with Session(engine("real")) as db,db.begin():
            live_bars.persist(db,lid,[bar[:-1]+[337]],5,closing,opening,closing)
    with Session(engine("real")) as db:
        assert db.scalar(select(IntradayBar.volume))==300


def test_disabled_source_and_wrong_provider_identity(sandbox,monkeypatch):
    configure(sandbox,monkeypatch)
    p=sandbox/"live-bars.json"
    cfg=json.loads(p.read_text())
    cfg["authorized"]=False
    p.write_text(json.dumps(cfg))
    assert live_bars.run(NOW)["state"]=="Disabled"
    cfg["authorized"]=True
    cfg["listings"][0]["isin"]="INX000000022"
    p.write_text(json.dumps(cfg))
    result=live_bars.run(NOW,httpx.MockTransport(feed),lambda _:None)
    assert result["failed"]==["NSE:ASHA"]
    assert not result["inserted"]


def test_waterfall_range(sandbox):
    rows = add_history(sandbox)
    first, second, third = [r["date"] for r in rows]
    with TestClient(app) as client:
        assert "function AtlasRange" in client.get("/atlas-market.js").text
        assert 'type="date"' not in client.get("/stock-time-travel").text
        assert "Imported EOD range" not in client.get("/atlas-nav.js").text
        dates = client.get("/api/time-travel/dates").json()["venues"]
        assert first in dates["NSE"]["days"] and first not in dates["BSE"]["days"]
        url = "/api/research/waterfall?dataset=real&paged=true&daily_view=period&exchange="
        full = client.get(url+"NSE").json()
        assert full["axis_days"] == [first, second, third, "2026-12-03"]
        assert client.get(url+"BSE").json()["axis_days"] == ["2026-12-03"]
        assert client.get(url+f"NSE&since={third}&day={first}").status_code == 422
        assert client.get(url+f"BSE&day={third}").status_code == 404
        sub = url+f"NSE&since={second}&day={third}"
        for suffix in ("", "&table=true"):
            frame = client.get(sub+suffix).json()
            assert frame["axis_days"] == [second, third]
            stock = next(x for x in frame["movers"] if x["symbol"]=="ASHA")
            assert int(stock["volume"]) == sum(int(r["volume"]) for r in rows[1:])
            assert stock["change"] == pytest.approx((float(rows[2]["close"])/float(rows[1]["close"])-1)*100)
            if not suffix:
                assert [p["timestamp"] for p in stock["trace"]] == [second, third]
        hist = client.get(f"/api/research/history/{asset()}?dataset=real&since={second}&through={third}").json()
        assert [p["day"] for p in hist["month"]] == [second, third]


def test_period_login_and_coverage(sandbox):
    import secrets
    from atlas import auth
    password = secrets.token_urlsafe(24)
    address = "atlas@example.invalid"
    auth.setup(address, password)
    headers = {"x-atlas-auth": "1"}
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/time-travel/dates").status_code == 401
        assert client.post("/api/auth/login", headers=headers,
                           json={"email": address, "password": password}).status_code == 200
        assert "AtlasFocus" in client.get("/atlas-market.js").text
        assert "History period" in client.get("/stock-time-travel").text
        rows = add_history(sandbox)
        url = f"/api/time-travel/history/{asset()}?as_of=2026-12-03&since="
        one = client.get(url+"2026-12-03").json()
        assert len(one["rows"]) == 1 and one["change"] is None
        five = client.get(url+"2021-12-03").json()
        assert five["start"] == "2021-12-03" and five["rows"][0]["day"] == rows[0]["date"]
        assert five["gaps"] and five["unknown_calendar_days"]
        client.post("/api/auth/logout", headers=headers)
        assert client.get("/api/time-travel/dates").status_code == 401


def test_shared_theme_and_calendar(sandbox):
    with TestClient(app) as client:
        for path in ("/", "/workspace/", "/stock-time-travel"):
            page = client.get(path).text
            assert page.count("/atlas-theme.css") == page.count("/atlas-dates.js") == 1
        theme = client.get("/atlas-theme.css")
        assert theme.headers["content-type"].startswith("text/css")
        assert "#000000" in theme.text and ".at-pills" in theme.text
        script = client.get("/atlas-market.js").text
        assert "at-home-date" in script
        assert 'a.jsx("h1",{children:"Stock Market Atlas"})' in script
        assert 'a.jsx("h1",{children:"Home"})' not in script
        assert "Last observed" in client.get("/stock-time-travel").text


def test_owner_daily_projection(sandbox,monkeypatch):
    """Synthetic dual-listed stock, two snapshots, and an official overlap."""
    from atlas import private_history as ph, unified, research
    from starlette.requests import Request
    from atlas.api import dashboard
    request=Request(dict(type="http",scheme="http",client=("127.0.0.1",5000),
                         path="/api/dashboard",query_string=b"local=1",headers=[(b"host",b"localhost")]))
    request.state.atlas_account="owner"
    identity="INX000000014"
    monkeypatch.setattr(ph,"reference",lambda ex,folder:{("ASHA","EQ"):{"2026-12-03":(identity,1410,1430,1400,1425.60,1284500)}})
    before=ph.sha(sandbox/"real.sqlite3")
    class Snapshot:
        status_code=200
        def __init__(self,url):
            self.day=url.split("=")[1]
        def __enter__(self):
            return self
        def __exit__(self,*args):
            pass
        def iter_bytes(self):
            row=dict(symbol="ASHA",series="EQ",isin=identity,open=1410,high=1430,low=1400,volume=1284500,
                     close={"2026-12-03":1425.61,"2026-12-04":1410,"2026-12-07":1420}[self.day])
            yield json.dumps(dict(data=[row],meta={"date":self.day,"exchange":"nse"})).encode()
    monkeypatch.setattr(httpx,"stream",lambda method,url,**kw:Snapshot(url))
    for day in (3,4,7):
        args=("NSE",date(2026,12,day),sandbox)
        ph.fetch_snapshot(*args,False)
        assert ph.fetch_snapshot(*args,True)["counts"]["new_rows"]==1
        assert ph.fetch_snapshot(*args,True)["counts"]["new_rows"]==0
    model=unified.view_engine(request)
    with Session(model) as db:
        res=dashboard(db,"real",q="ASHA",latest_prices=True,group_isin=True)
        assert res["day"]=="2026-12-07"
        assert res["metrics"]["compared"]==res["metrics"]["up"]==1
        assert len(res["items"])==2
        items={r["exchange"]:r for r in res["items"]}
        assert items["BSE"]["close"] is None
        assert items["NSE"]["close"]==1420 and items["NSE"]["origin"]=="TejHQ"
        assert dashboard(db,"real",day="2026-12-04")["metrics"]["compared"]==0
    rows=research.stock_history(asset(),"real",request=request)["bars"]
    assert [b["origin"] for b in rows]==["Official","TejHQ","TejHQ"]
    assert rows[0]["close"]==1425.60
    assert len(timeline.history(asset(),request=request)["rows"])==3
    assert len(timeline.history(asset())["rows"])==1
    request.state.atlas_account="member"
    assert unified.view_engine(request) is engine("real")
    request.state.atlas_account="owner"
    request.scope["client"]=("192.0.2.8",80)
    assert unified.view_engine(request) is engine("real")
    assert ph.sha(sandbox/"real.sqlite3")==before


def test_snapshot_wrong_date_or_exchange():
    from atlas.private_history import snapshot_rows
    for meta in [{"date":"2026-12-22"},{"exchange":"BSE"}]:
        with pytest.raises(ValueError):
            list(snapshot_rows(json.dumps({"meta":meta,"data":[{}]}),"NSE","2026-12-24"))
