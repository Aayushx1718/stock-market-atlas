import csv
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from atlas.api import app
from atlas.db import engine
from atlas.importer import import_file
from atlas.prepare import assemble

DAY = "2026-12-03"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "demo"


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine.cache_clear()
    monkeypatch.setenv("ATLAS_DATA_DIR", str(tmp_path / "database"))
    with TestClient(app) as api:
        yield api
    for name in ("demo", "real"):
        engine(name).dispose()
    engine.cache_clear()


def load_demo():
    for venue in ("NSE", "BSE"):
        for kind in ("master", "daily"):
            put(FIXTURES / f"{venue.lower()}-{kind}.csv", venue, kind)


def put(path, exchange, kind="daily", **kwargs):
    return import_file(path, exchange=exchange, kind=kind, day=DAY, dataset="demo", **kwargs)


def compare(client, query, day=DAY):
    response = client.get("/api/listings", params={"q": query})
    listing = response.json()["items"][0]
    response = client.get(f"/api/compare/{listing['id']}", params={"day": day})
    assert response.status_code == 200
    return response.json()["venues"]


def test_dual_listed_closes_match_both_source_files(client):
    load_demo()
    results = compare(client, "INX000000014")
    assert [result["listing"]["key"] for result in results] == ["ASHA", "590101"]
    for result in results:
        path = FIXTURES / f"{result['exchange'].lower()}-daily.csv"
        with path.open(newline="") as file:
            row = next(row for row in csv.DictReader(file) if row["key"] == result["listing"]["key"])
        assert row["date"] == DAY
        assert {field: result["quote"][field] for field in ("open", "high", "low", "close", "volume")} == {
            field: row[field] for field in ("open", "high", "low", "close", "volume")}
        assert result["quote"]["file"] == path.name
        assert result["quote"]["imported_at"].endswith("+00:00")


def test_duplicate_repack_keeps_counts_and_provenance(client, tmp_path):
    load_demo()
    original = compare(client, "Asha")
    zipped = tmp_path / "repack.zip"
    with ZipFile(zipped, "w") as archive:
        archive.write(FIXTURES / "bse-daily.csv", "member.csv")
    assert put(zipped, "BSE") == {"duplicate": True, "accepted": 4, "rejected": 2}
    assert compare(client, "Asha") == original
    assert client.get("/api/coverage").json()["items"][0]["rejected"] == 2


def test_invalid_and_absent_rows_have_distinct_reasons(client):
    load_demo()
    nse, bse = compare(client, "Indus")
    assert nse["quote"]["close"] == "470.20"
    assert bse["quote"] is None and "rejected" in bse["reason"]
    nse, bse = compare(client, "Konkan")
    assert nse["listing"] is None and "No matching listing" in nse["reason"]
    assert bse["quote"] is None and "No quote row" in bse["reason"]
    assert all(item["quote"] is None and "No daily file" in item["reason"]
               for item in compare(client, "Asha", "2026-12-04"))
    assert client.get("/api/listings", params={"dataset": "real"}).json()["total"] == 0


def test_coverage_and_filters(client):
    load_demo()
    assert [(item["exchange"], item["expected"], item["matched"], item["missing"], item["rejected"])
            for item in client.get("/api/coverage").json()["items"]] == [
                ("BSE", 6, 4, 2, 2), ("NSE", 6, 6, 0, 0)]
    result = client.get("/api/listings", params={"exchange": "BSE", "segment": "SME", "status": "matched"})
    assert [item["symbol"] for item in result.json()["items"]] == ["NEELAM", "SAHYADRI"]
    assert client.get("/api/listings", params={"status": "missing"}).json()["total"] == 2


def test_unknown_schema_fails_and_explicit_zip_mapping_works(client, tmp_path):
    put(FIXTURES / "nse-master.csv", "NSE", "master")
    archive_path = tmp_path / "source.zip"
    with ZipFile(archive_path, "w") as archive:
        archive.writestr("nested/raw.csv", "ID,DATE,O,H,L,C,V\nASHA,2026-12-03,11,13,10,12,0\n")
    with pytest.raises(ValueError, match="Invalid CSV headers"):
        put(archive_path, "NSE")
    config = {"columns": dict(zip(("key", "date", "open", "high", "low", "close", "volume"),
                                  ("ID", "DATE", "O", "H", "L", "C", "V")))}
    assert put(archive_path, "NSE", config=config)["accepted"] == 1
    nse, _ = compare(client, "Asha")
    assert nse["quote"]["volume"] == "0"
    assert nse["quote"]["file"] == "source.zip / nested/raw.csv"


def test_same_ticker_and_company_without_isin_do_not_link(client, tmp_path):
    nse = tmp_path / "nse.csv"
    bse = tmp_path / "bse.csv"
    header = "key,symbol,company,isin,segment\n"
    nse.write_text(header + "SAME,SAME,Shared Name,,Mainboard\n")
    bse.write_text(header + "123,SAME,Shared Name,,Mainboard\n")
    put(nse, "NSE", "master")
    put(bse, "BSE", "master")
    nse_quote = tmp_path / "quotes.csv"
    nse_quote.write_text("key,date,open,high,low,close,volume\nSAME,2026-12-03,1,1,1,1,10\n")
    put(nse_quote, "NSE")
    results = compare(client, "Shared Name")
    assert sum(item["listing"] is not None for item in results) == 1
    assert any(item["reason"] and "no ISIN" in item["reason"] for item in results)


def test_mapped_mainboard_and_sme_parts_form_one_master(client, tmp_path):
    root = tmp_path
    (root / "a.csv").write_text("Code,Name,Identity\nONE,First Equity,INX000000014\n")
    (root / "b.csv").write_text("Code,Name,Identity\nTWO,Second Equity,INX000000022\n")
    for name, segment in (("a", "Mainboard"), ("b", "SME")):
        (root / f"{name}.json").write_text(
            '{"columns":{"key":"Code","company":"Name","symbol":"Code","isin":"Identity"},'
            f'"segment":"{segment}"' + '}')
    output = root / "combined.csv"
    assemble([(root / f"{name}.csv", root / f"{name}.json") for name in ("a", "b")], output)
    assert put(output, "NSE", "master")["accepted"] == 2
    assert client.get("/api/listings", params={"segment": "SME"}).json()["total"] == 1


def test_undated_real_master_stays_visible_and_records_download(client):
    import_file(FIXTURES / "nse-master.csv", exchange="NSE", kind="master",
                day=None, downloaded_on="2026-12-05", download_time_zone="IST")
    params = {"dataset": "real", "status": "not_imported"}
    result = client.get("/api/listings", params=params).json()
    assert result["total"] == 6 and result["day"] is None
    assert all(item["status"] == "not_imported" for item in result["items"])
    audit = client.get("/api/imports", params={"dataset": "real"}).json()
    assert len(audit["pending"]) == 3
    assert audit["items"][0]["day"] is None
    assert audit["items"][0]["downloaded_on"] == "2026-12-05"
    assert audit["items"][0]["time_zone"] == "IST"
    assert client.get("/api/listings").json()["total"] == 0


def test_real_comparison_requires_two_traded_quotes_same_date(client):
    for venue in ("NSE", "BSE"):
        import_file(FIXTURES / f"{venue.lower()}-master.csv", exchange=venue,
                    kind="master", day=DAY)
    import_file(FIXTURES / "nse-daily.csv", exchange="NSE", kind="daily", day=DAY)
    params = {"dataset": "real", "q": "Asha"}
    selected = client.get("/api/listings", params=params).json()["items"][0]
    url = f"/api/compare/{selected['id']}"
    compare_params = {"dataset": "real", "day": DAY}
    incomplete = client.get(url, params=compare_params).json()
    assert not incomplete["ready"] and all(item["quote"] is None for item in incomplete["venues"])
    import_file(FIXTURES / "bse-daily.csv", exchange="BSE", kind="daily", day=DAY)
    complete = client.get(url, params=compare_params).json()
    assert complete["ready"]
    assert [item["quote"]["close"] for item in complete["venues"]] == ["1425.60", "1424.85"]
    assert not client.get(url, params={**compare_params, "day": "2026-12-04"}).json()["ready"]


def test_replay_boundaries_and_shared_breadth(client):
    path = "/api/research/replay"
    first = client.get(path, params={"day": DAY, "step": 0}).json()
    assert first["clock"] == f"{DAY}T09:20:00+05:30"
    assert first["symbols"] == ["NSE:ASHA"]
    assert all(row["timestamp"] <= first["clock"] for row in first["bars"])
    assert {item["symbol"] for item in first["rankings"]} == {"NSE:ASHA"}
    assert sum(first["breadth"].values()) == 1
    later = client.get(path, params={"day": DAY, "step": 2, "symbol": "BSE:590103"}).json()
    assert later["clock"] == f"{DAY}T09:40:00+05:30"
    assert len(later["bars"]) == 1 and later["bars"][0]["timestamp"] == later["clock"]
    assert sum(later["breadth"].values()) == len(later["rankings"]) == 3
    assert client.get(path, params={"dataset": "real"}).json()["days"] == []


def test_swing_next_open_sizing_stop_and_no_lookahead():
    from datetime import date, timedelta

    from atlas.research import swing

    day = date(2026, 11, 1)
    bars = [{"day": str(day + timedelta(days=i)), "open": 99, "high": 100,
             "low": 98, "close": 99, "volume": 1000} for i in range(24)]
    bars[20].update(high=111, close=110)
    bars[21].update(open=120, high=121, low=110, close=118)
    bars[22].update(open=400, high=415, low=390, close=410)
    before_fill = swing(bars[:21], {}, 100_000, .01, .05, 0, 0)
    assert before_fill["trades"] == [] and not before_fill["open_position"]
    result = swing(bars, {}, 100_000, .01, .05, 0, 0)
    trade = result["trades"][0]
    assert trade["signal"] == bars[20]["day"]
    assert trade["entry_day"] == trade["exit_day"] == bars[21]["day"]
    assert trade["entry"] == 120 and trade["quantity"] == 166 and trade["exit"] == 114
    assert result["curve"][:22] == swing(bars[:22], {}, 100_000, .01, .05, 0, 0)["curve"]


def test_daily_verified_venue_and_instrument_rules(client, tmp_path):
    put(FIXTURES / "nse-master.csv", "NSE", "master")
    source = tmp_path / "guarded.csv"
    source.write_text(
        "key,date,open,high,low,close,volume,VENUE,ASSET\n"
        "ASHA,2026-12-03,10,12,9,11,20,NSE,SHARE\n"
        "DHARA,2026-12-03,10,12,9,11,20,BSE,SHARE\n"
        "INDUS,2026-12-03,10,12,9,11,20,NSE,ETF\n"
    )
    config = {"columns": {field: field for field in
                          ("key", "date", "open", "high", "low", "close", "volume")},
              "require": {"VENUE": ["NSE"], "ASSET": ["SHARE"]}}
    assert put(source, "NSE", config=config) == {"duplicate": False, "accepted": 1, "rejected": 2}
    report = client.get("/api/imports").json()
    assert {row["reason"] for row in report["rejection_reasons"]} == {
        "Unexpected value for VENUE", "Unexpected value for ASSET"}


def test_dashboard_uses_matching_source_reference_and_separates_staged_peer(client, tmp_path):
    nse = tmp_path / "database" / "raw" / "nse"
    bse = nse.parent / "bse"
    nse.mkdir(parents=True)
    bse.mkdir()
    header = ("TradDt,BizDt,Src,Sgmt,FinInstrmTp,ISIN,TckrSymb,FinInstrmId,"
              "OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol,PrvsClsgPric\n")
    file = nse / f"BhavCopy_NSE_CM_0_0_0_{DAY.replace('-', '')}_F_0000.csv"
    file.write_text(header + f"{DAY},{DAY},NSE,CM,STK,INX000000014,ASHA,1,100,115,98,110,50,100\n")
    bse_file = bse / file.name.replace("NSE", "BSE")
    bse_file.write_text(header + f"{DAY},{DAY},BSE,CM,STK,INX000000014,ASHA,590101,95,111,90,109,20,100\n")
    mapping = {"columns": dict(zip(("key", "date", "open", "high", "low", "close", "volume"),
                                   ("TckrSymb", "TradDt", "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol")))}
    import_file(FIXTURES / "nse-master.csv", exchange="NSE", day=DAY, kind="master")
    import_file(file, exchange="NSE", day=DAY, kind="daily", config=mapping)
    dashboard = client.get("/api/dashboard", params={"dataset": "real", "q": "Asha", "sort": "volume"}).json()
    assert dashboard["metrics"] == {"listings": 6, "matched": 1, "compared": 1, "up": 1,
                                    "down": 0, "flat": 0, "volume": "50"}
    listing = dashboard["items"][0]
    assert listing["change"] == 10
    evidence = client.get(f"/api/compare/{listing['id']}", params={"dataset": "real", "day": DAY}).json()
    assert not evidence["ready"]
    assert [(item["status"], item["quote"]["close"]) for item in evidence["evidence"]] == [
        ("imported", "110"), ("source", "109")]
    audit = client.get("/api/imports", params={"dataset": "real"}).json()
    assert audit["staged"][0]["exchange"] == "BSE"
    coverage = client.get("/api/coverage", params={"dataset": "real"}).json()
    assert [item["exchange"] for item in coverage["items"]] == ["NSE"]


def test_waterfall_reuses_clock_for_traces_rankings_table_and_focus(client):
    load_demo()
    route = "/api/research/waterfall"
    final = client.get(route, params={"dataset": "demo", "day": DAY}).json()
    assert len(final["movers"]) > 5
    assert [mover["change"] for mover in final["movers"]] == sorted(
        (mover["change"] for mover in final["movers"]), reverse=True)
    earlier = client.get(route, params={"dataset": "demo", "day": DAY, "step": 2,
                                        "focus": final["movers"][0]["id"]}).json()
    assert earlier["clock"] == f"{DAY}T09:40:00+05:30"
    assert len(earlier["movers"]) == 3
    assert len(earlier["benchmark"]) == 3
    assert all(point["timestamp"] <= earlier["clock"]
               for row in earlier["movers"] + earlier["items"] for point in row["trace"])
    assert all(point["timestamp"] <= earlier["clock"] for point in earlier["benchmark"])
    assert all(bar["timestamp"] <= earlier["clock"] for bar in earlier["detail"]["bars"])
    sector = client.get(route, params={"dataset": "demo", "day": DAY, "sector": "Energy"}).json()
    assert sector["movers"]
    assert all(row["sector"] == "Energy" for row in sector["movers"] + sector["items"])


def test_waterfall_real_mode_never_uses_demo_intraday(client):
    import_file(FIXTURES / "nse-master.csv", exchange="NSE", day=DAY, kind="master")
    import_file(FIXTURES / "nse-daily.csv", exchange="NSE", day=DAY, kind="daily")
    frame = client.get("/api/research/waterfall", params={"dataset": "real", "step": 2}).json()
    assert frame["day"] == DAY
    assert frame["benchmark"] == [] and frame["clock"] is None and frame["steps"] == 0
    assert frame["total"] == 6 and frame["metrics"]["matched"] == 6
    assert frame["movers"] == []  # Synthetic files in this test provide no official previous close.


def test_portfolio_average_cost_partial_sale_and_unpriced_holding(client):
    import_file(FIXTURES / "nse-master.csv", exchange="NSE", kind="master", day=DAY)
    import_file(FIXTURES / "nse-daily.csv", exchange="NSE", kind="daily", day=DAY)
    buy = {"date": DAY, "exchange": "NSE", "symbol": "ASHA", "side": "BUY",
           "quantity": 10, "price": "100", "charges": "10"}
    sell = {**buy, "side": "SELL", "quantity": 4, "price": "120", "charges": "4"}
    unknown = {**buy, "exchange": "BSE", "symbol": "UNKNOWN", "quantity": 2, "charges": "0"}
    url = "/api/personal/portfolio"
    response = client.post(url, json={"transactions": [buy, sell, unknown]})
    assert response.status_code == 200
    data = response.json()
    priced = next(row for row in data["holdings"] if row["exchange"] == "NSE")
    assert (priced["quantity"], priced["invested"], priced["realized"], priced["average_cost"]) == (6, "606.00", "72.00", "101.00")
    assert priced["market_value"] == "8553.60"
    assert data["summary"]["priced_unrealized"] == "7947.60"
    assert data["summary"]["unpriced_count"] == 1
    assert data["summary"]["invested"] == "806.00" and data["summary"]["priced_value"] == "8553.60"
    assert data["holdings"][0]["market_value"] is None
    assert client.post(url, json={"transactions": [sell]}).status_code == 422
    assert client.post(url, json={"transactions": []}).json()["holdings"] == []


def test_portfolio_csv_is_validated_as_one_batch(client):
    url = "/api/personal/portfolio/import"
    head = "date,exchange,symbol,side,quantity,price,charges\n"
    buy = f"{DAY},nse,asha,buy,10,100,10\n"
    partial = f"{DAY},NSE,ASHA,SELL,4,120,4\n"
    response = client.post(url, json={"transactions": [], "csv_text": head+buy+partial})
    assert response.status_code == 200
    assert response.json()["summary"]["priced_value"] is None
    assert response.json()["holdings"][0]["realized"] == "72.00"
    assert client.post(url, json={"transactions": [], "csv_text": head+partial}).status_code == 422


def test_research_thresholds_explanations_and_forecast_guard(client):
    import_file(FIXTURES / "nse-master.csv", exchange="NSE", kind="master", day=DAY)
    import_file(FIXTURES / "nse-daily.csv", exchange="NSE", kind="daily", day=DAY)
    url = "/api/investment/screener"
    assert client.get(url, params={"min_price": 100, "max_price": 10}).status_code == 422
    row = client.get(url, params={"q": "ASHA", "min_price": 1300, "max_price": 1500,
                                 "min_turnover": 100}).json()["items"][0]
    assert len(row["why"]) == 4 and row["signals"] == [] and row["fundamentals"] is None
    assert client.get(url, params={"min_return": 0}).json()["items"] == []
    result = client.get(f"/api/investment/forecast/{row['id']}").json()
    assert result == {"available": False, "observations": 1, "minimum": 120, "as_of": DAY}


def test_forecast_evaluates_both_horizons_against_last_close():
    from datetime import date, timedelta
    from atlas.investment import evaluate_forecast

    bars = [((date(2025, 1, 1) + timedelta(days=i)).isoformat(), 100.0 + i) for i in range(130)]
    result = evaluate_forecast(bars)
    assert result["available"] and result["test_start"] == bars[91][0]
    assert [row["horizon"] for row in result["estimates"]] == [5, 20]
    assert [row["baseline_mae"] for row in result["estimates"]] == [5, 20]
    assert all(row["mae"] > row["baseline_mae"] and row["high"] >= row["low"] for row in result["estimates"])


def test_ipo_csv_rejects_invalid_dates_and_unverified_domains(client):
    url = "/api/investment/ipos/import"
    headers = "name,open_date,close_date,listing_date,price_low,price_high,lot_size,source_url\n"
    row = "Test Issue,2026-12-02,2026-12-05,2026-12-10,100,110,10,https://www.nseindia.com/\n"
    assert client.post(url, json={"csv_text": headers+row}).json()["issues"][0]["lot_size"] == 10
    assert client.post(url, json={"csv_text": headers+row.replace("www.nseindia.com", "nseindia.com.example.org")}).status_code == 422
    assert client.post(url, json={"csv_text": headers+row.replace("2026-12-10", "2026-12-03")}).status_code == 422


def test_home_shows_last_quote_without_counting_it_in_current_breadth(client, tmp_path):
    earlier = "2026-12-02"
    import_file(FIXTURES / "nse-master.csv", exchange="NSE", kind="master", day=earlier)
    old_file = tmp_path / "daily.csv"
    old_file.write_text("key,date,open,high,low,close,volume\nASHA,2026-12-02,10,10,10,10,5\n")
    import_file(old_file, exchange="NSE", kind="daily", day=earlier)
    old_file.write_text("key,date,open,high,low,close,volume\nDHARA,2026-12-03,20,20,20,20,5\n")
    import_file(old_file, exchange="NSE", kind="daily", day=DAY)
    result = client.get("/api/dashboard", params={"dataset": "real", "latest_prices": True, "q": "ASHA"}).json()
    assert result["metrics"]["matched"] == 1
    assert [(item["quote_day"], item["close"], item["status"]) for item in result["items"]] == [(earlier, 10, "older_quote")]
