"""Exercise the scheduled path only with the repository's demo source rows."""
import csv
import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from atlas import auto_eod as job
from atlas.api import app
from atlas.db import Quote, Source, engine

DEMO = Path(__file__).resolve().parents[1] / "fixtures" / "demo"
NOW = datetime(2026, 12, 3, 18, tzinfo=job.IST)


def sample(exchange):
    def rows(kind):
        with (DEMO / f"{exchange.lower()}-{kind}.csv").open() as stream:
            return list(csv.DictReader(stream))

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow("Src Sgmt TradDt BizDt FinInstrmTp SctySrs FinInstrmId ISIN TckrSymb FinInstrmNm OpnPric HghPric LwPric ClsPric TtlTradgVol".split())
    for listing, quote in zip(rows("master")[:2], rows("daily")[:2]):
        writer.writerow([exchange, "CM", quote["date"], quote["date"], "STK",
                         "EQ" if exchange == "NSE" else "A", listing["key"], listing["isin"],
                         listing["symbol"], listing["company"], *list(quote.values())[2:]])
    name = f"BhavCopy_{exchange}_CM_0_0_0_20261203_F_0000.csv"
    return name, output.getvalue().encode()


def prepare(folder):
    config = {}
    for exchange in job.VENUES:
        target = folder / "eod-inbox" / exchange
        target.mkdir(parents=True)
        if exchange == "NSE":
            (target / "master-2026-12-03.csv").write_bytes((DEMO / "nse-master.csv").read_bytes())
        name, payload = sample(exchange)
        (target / name).write_bytes(payload)
        config[exchange] = dict(authorized=True, inbox=True, master_inbox=True)
    (folder / "auto-eod.json").write_text(json.dumps(config), encoding="utf-8-sig")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    engine.cache_clear()
    monkeypatch.setenv("ATLAS_DATA_DIR", str(tmp_path))
    prepare(tmp_path)
    yield tmp_path
    for dataset in ("real", "demo"):
        engine(dataset).dispose()
    engine.cache_clear()


def test_roll_forward_and_details(workspace):
    with TestClient(app) as client:
        assert client.get("/api/dashboard?dataset=real").json()["items"] == []
        job.run_once(NOW.replace(hour=15, minute=59))
        assert not client.get("/api/dashboard?dataset=real").json()["days"]
        assert all("Imported" in v for v in job.run_once(NOW).values())
        job.run_once(NOW + timedelta(hours=1))
        status = client.get("/api/eod-import-status").json()["exchanges"]
        assert [(x["priced"], x["master_listings"]) for x in status] == [(2, 6), (2, None)]
        for exchange in job.VENUES:
            name, payload = sample(exchange)
            job.import_final(exchange, "2026-12-03", name, payload)
            items = client.get(f"/api/listings?dataset=real&exchange={exchange}&q=ASHA").json()["items"]
            stock = client.get(f"/api/disclosures/stock/{items[0]['id']}?dataset=real").json()
            assert stock["quote"]["file"] == name
            assert stock["quote"]["close"] == ("1425.60" if exchange == "NSE" else "1424.85")
            assert stock["company"] is None
        with Session(engine("real")) as db:
            assert db.scalar(select(func.count()).select_from(Quote)) == 4
            assert db.scalar(select(func.count()).select_from(Source).where(Source.kind == "daily")) == 2


def test_download_retry_zip_and_isolation(workspace):
    config = {x: dict(authorized=True, master_inbox=True, url_template=
              f"https://example.invalid/BhavCopy_{x}_CM_0_0_0_{{yyyymmdd}}_F_0000.csv.zip") for x in job.VENUES}
    (workspace / "auto-eod.json").write_text(json.dumps(config))
    calls = []

    def fetch(url, now):
        calls.append(url)
        if "BSE" in url:
            raise job.DownloadError("Forbidden", terminal=True)
        if now == NOW:
            raise job.DownloadError("Pending", pending=True)
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr(*sample("NSE"))
        return data.getvalue()

    first = job.run_once(NOW, fetch)
    assert "Waiting" in first["NSE"] and "Failed" in first["BSE"]
    job.run_once(NOW + timedelta(minutes=29), fetch)
    assert len(calls) == 2
    assert "Imported" in job.run_once(NOW + job.INTERVAL, fetch)["NSE"]
    assert len(calls) == 3


def test_wrong_identity_and_date(workspace):
    name, data = sample("NSE")
    (workspace / "eod-inbox" / "NSE" / name).write_bytes(data.replace(b"INX000000022", b"INX000000014"))
    name, data = sample("BSE")
    (workspace / "eod-inbox" / "BSE" / name).write_bytes(data.replace(b"2026-12-03", b"2026-12-04"))
    result = job.run_once(NOW)
    assert "ISIN mismatch" in result["NSE"] and "date" in result["BSE"]
    with Session(engine("real")) as db:
        assert not db.scalar(select(Quote))
        assert not db.scalar(select(Source).where(Source.kind == "daily"))


def test_late_publication(workspace):
    name, payload = sample("BSE")
    path = workspace / "eod-inbox" / "BSE" / name
    path.rename(path.with_suffix(".partial"))
    for i in range(8):
        assert "Waiting" in job.run_once(NOW + i * job.INTERVAL)["BSE"]
    path.write_bytes(payload)
    assert "Imported" in job.run_once(NOW + timedelta(hours=7))["BSE"]


def test_reviewed_inbox_rejects_incomplete_bundle(workspace):
    config = json.loads((workspace / "auto-eod.json").read_text(encoding="utf-8-sig"))
    config["NSE"]["reviewed_inbox"] = True
    (workspace / "auto-eod.json").write_text(json.dumps(config))
    folder = workspace / "eod-inbox" / "reviewed"
    folder.mkdir()
    path = folder / "review.json"
    path.write_text('{"companies":[{}]}')
    assert "Import check failed" in job.run_once(NOW)["Reviewed files"]
    assert not list(folder.glob("*.done"))
    assert not list((workspace / "disclosures").glob("*.json"))


def test_setup_preserves_config_and_master(workspace, monkeypatch):
    import sys
    from atlas import setup_eod
    path = workspace / "auto-eod.json"
    original = path.read_bytes()
    monkeypatch.setattr(sys, "argv", ["setup_eod", "--inbox", "NSE", "BSE"])
    engine("real")
    with pytest.raises(SystemExit):
        setup_eod.main()
    assert path.read_bytes() == original
    path.rename(workspace / "old.json")
    setup_eod.main()
    assert all(job.config_for(x)[0]["inbox"] for x in job.VENUES)
    job.refresh_master("NSE", NOW)
    with pytest.raises(ValueError, match="preserved"):
        setup_eod.bootstrap(workspace, "2026-12-03")


def test_bse_rollover(workspace):
    from atlas.market_calendar import market_status
    result = market_status("BSE", datetime(2026, 12, 31, 16, tzinfo=job.IST))
    assert result["next"] == "2027-01-01T09:15:00+05:30"


def test_nse_bootstrap_from_both_segments(workspace):
    from atlas.setup_eod import bootstrap
    with (DEMO / "nse-master.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    for segment, filename, columns, series in [
        ("Mainboard", "EQUITY_L.csv", "SYMBOL,NAME OF COMPANY, ISIN NUMBER, SERIES", "EQ"),
        ("SME", "SME_EQUITY_L.csv", "SYMBOL,NAME_OF_COMPANY,ISIN_NUMBER,SERIES", "SM"),
    ]:
        with (workspace / filename).open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(columns.split(","))
            for row in rows:
                if row["segment"] == segment:
                    writer.writerow([row["symbol"], row["company"], row["isin"], series])
    assert bootstrap(workspace, "2026-12-03")["accepted"] == 6
    with Session(engine("real")) as session:
        assert job.master_snapshot(session, "NSE").day == ""


def test_scheduler_entrypoint(workspace, monkeypatch, capsys):
    import sys

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    engine("real")
    monkeypatch.setattr(job, "datetime", Clock)
    monkeypatch.setattr(sys, "argv", ["auto_eod"])
    job.main()
    assert capsys.readouterr().out.count("· Imported ·") == 2
    job.main()
    assert "· Imported ·" not in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["auto_eod", "--status"])
    job.main()
    assert '"priced": 2' in capsys.readouterr().out


def test_bse_identity_conflict_rolls_back(workspace):
    # Existing BSE listing identifiers are immutable across sessions.
    from atlas.importer import import_file
    import_file(DEMO / "bse-master.csv", kind="master", exchange="BSE", day="2026-12-03")
    name, data = sample("BSE")
    (workspace / "eod-inbox" / "BSE" / name).write_bytes(data.replace(b"INX000000022", b"INX000000014"))
    assert "ISIN mismatch" in job.run_once(NOW)["BSE"]
    with Session(engine("real")) as session:
        assert not job.quote_days(session, "BSE")
        assert job.quote_days(session, "NSE") == ["2026-12-03"]


@pytest.mark.parametrize("month,day,hour,expected", [
    (1, 15, 10, "Closed"), (2, 1, 10, "Open"), (11, 8, 14, "Closed"),
    (11, 8, 15, "Open"), (12, 25, 10, "Closed"),
])
def test_bse_2026_notices(workspace, month, day, hour, expected):
    from atlas.market_calendar import market_status
    assert market_status("BSE", datetime(2026, month, day, hour, tzinfo=job.IST))["status"] == expected


def test_safe_catchup_and_repeat(workspace):
    from atlas.catch_up import report
    job.refresh_master("NSE", NOW)
    assert report(NOW.date(), NOW.date(), now=NOW)==2
    assert report(NOW.date(), NOW.date(), apply=True, now=NOW)==0
    assert report(NOW.date(), NOW.date(), apply=True, now=NOW+timedelta(minutes=1))==0
    assert list(workspace.glob("before-catchup-*.sqlite3"))
    with Session(engine("real")) as db:
        assert db.scalar(select(func.count()).select_from(Quote))==4


def test_year_inbox_checkpoint(workspace):
    from atlas.year_report import run
    from datetime import date
    with TestClient(app) as client:
        client.get("/api/dashboard?dataset=real")
        job.refresh_master("NSE", NOW)
        window = (date(2026,1,1), date(2026,12,24))
        now = NOW.replace(day=24)
        before = run(*window, now=now)
        assert len(before) == 486
        for ex in job.VENUES:
            dates = {r["day"] for r in before if r["exchange"] == ex}
            assert {"2026-02-01", "2026-11-08"} <= dates
            assert "2026-01-26" not in dates
        first = run(*window, batch=1, apply=True, now=now)
        assert sum(r["quotes"] for r in first) == 4
        assert run(*window, batch=1, apply=True, now=now) == first
        folder = workspace/"history-checkpoints"
        assert len(list(folder.glob("*.sqlite3"))) == 1
        for checkpoint in folder.glob("*.json"):
            assert len(json.loads(checkpoint.read_text())["2026-12-03"]["sha256"]) == 64


def test_offline_restart_and_task_guards(workspace):
    config = workspace / "auto-eod.json"
    original = json.loads(config.read_text(encoding="utf-8-sig"))
    config.write_text("{}")
    assert all("not configured" in v for v in job.run_once(NOW, lambda *_: pytest.fail("network")).values())
    for item in original.values():
        item["start_from"] = "2026-12-03"
    config.write_text(json.dumps(original))
    # Resume on Saturday after missing Thursday and Friday.
    resumed = NOW + timedelta(days=2)
    assert all("Waiting" in v for v in job.run_once(resumed).values())
    engine("real").dispose()
    engine.cache_clear()
    assert all("Imported" in v for v in job.run_once(resumed+timedelta(minutes=31)).values())
    for script in ("register-intraday.ps1", "register-daily.ps1"):
        text = (DEMO.parents[1] / "scripts" / script).read_text()
        for flag in ("-AtLogOn", "-StartWhenAvailable", "-MultipleInstances IgnoreNew", "Get-ScheduledTask"):
            assert flag in text
