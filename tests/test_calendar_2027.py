import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from atlas import auto_eod
from atlas.api import app
from atlas.market_calendar import IST, read_calendar


@pytest.fixture(params=["NSE", "BSE"])
def exchange(request, tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_DATA_DIR", str(tmp_path))
    return request.param


def status(client, exchange, at):
    response = client.get("/api/market-status", params={"exchange": exchange, "at": at + "+05:30"})
    assert response.status_code == 200
    return response.json()


def test_calendar(exchange, tmp_path):
    with TestClient(app) as client:
        for day, expected in [("01-01", "Open"), ("01-02", "Closed"),
                              ("01-26", "Closed"), ("10-29", "Unknown")]:
            assert status(client, exchange, f"2027-{day}T10:00:00")["status"] == expected
        if exchange == "NSE":
            rollover = status(client, exchange, "2026-12-31T16:00:00")
            assert rollover["next"] == "2027-01-01T09:15:00+05:30"

        calendar = read_calendar(exchange, 2027)
        calendar["overrides"]["2027-01-01"] = []
        local = tmp_path / "calendars" / f"{exchange}-2027.json"
        local.parent.mkdir(exist_ok=True)
        local.write_text(json.dumps(calendar), encoding="utf-8")
        assert status(client, exchange, "2027-01-01T10:00:00")["status"] == "Closed"


@pytest.mark.parametrize("day, eligible", [("01-01", True), ("01-02", False),
                                           ("01-26", False), ("10-29", False)])
def test_eod_claim(exchange, day, eligible, monkeypatch):
    now = datetime.fromisoformat(f"2027-{day}T18:00:00").replace(tzinfo=IST)
    monkeypatch.setattr(auto_eod, "master_snapshot", lambda *args: True)
    db = create_engine("sqlite://")
    auto_eod.Base.metadata.create_all(db)
    with Session(db) as session:
        assert auto_eod.claim(session, exchange, {}, now) == (now.date() if eligible else None)
