"""Local account preferences. No profile identifiers supplied by the client."""
import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, SecretStr

from atlas import auth
from atlas.auto_eod import root

router = APIRouter()
pages = Path(__file__).with_name("travel")


class Preferences(BaseModel):
    name: str = Field("", max_length=60)
    theme: Literal["dark", "light", "system"] = "dark"
    zone: Literal["Asia/Kolkata", "UTC"] = "Asia/Kolkata"
    venue: Literal["", "NSE", "BSE"] = ""
    period: Literal["1M", "3M", "6M", "1Y", "5Y", "All"] = "3M"
    chart: Literal["Line", "Area", "Candlestick"] = "Line"
    adjusted: bool = True
    mint: bool = False


def account(request):
    key = request.state.atlas_account
    if not key:
        raise HTTPException(401, "Local sign-in required")
    return key


def personal(request):
    return (request.client and request.client.host in ("127.0.0.1", "::1") and
            request.url.hostname in ("localhost", "127.0.0.1", "::1") and
            not any(h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host"))
            and account(request) == "owner")


def read(db, key):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='atlas_preferences'").fetchone():
        row = db.execute("SELECT body FROM atlas_preferences WHERE id=?", (key,)).fetchone()
        if row:
            return Preferences.model_validate_json(row[0])
    return Preferences()


@router.get("/settings")
def settings():
    return FileResponse(pages / "settings.html")


@router.get("/atlas-options.js")
def options():
    return FileResponse(pages / "options.js", media_type="application/javascript")


@router.get("/api/options")
def profile(request: Request):
    key = account(request)
    with closing(sqlite3.connect(auth.account_path())) as db:
        email = db.execute("SELECT email FROM account" if key == "owner" else
                           "SELECT email FROM member_accounts WHERE id=?", () if key == "owner" else (key,)).fetchone()[0]
        return dict(email=email, role="Owner" if key == "owner" else "Member",
                    preferences=read(db, key), personal=bool(personal(request)),
                    provider=(root() / "live-bars.json").is_file())


@router.post("/api/options")
def save(request: Request, prefs: Preferences):
    auth.local_auth(request)
    key = account(request)
    with closing(sqlite3.connect(auth.account_path())) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if prefs.mint != read(db, key).mint and not personal(request):
            raise HTTPException(403, "Mint requires a personal local owner session")
        db.execute("CREATE TABLE IF NOT EXISTS atlas_preferences(id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO atlas_preferences VALUES (?,?)", (key, prefs.model_dump_json()))
    return prefs


class Change(BaseModel):
    current: SecretStr
    replacement: SecretStr


@router.post("/api/options/password")
def change(request: Request, payload: Change):
    auth.local_auth(request)
    key = account(request)
    password = payload.replacement.get_secret_value()
    if not 12 <= len(password) <= 128 or len(payload.current.get_secret_value()) > 128:
        raise HTTPException(400, "Check password length")
    table, identifier = ("account", 1) if key == "owner" else ("member_accounts", key)
    with closing(sqlite3.connect(auth.account_path())) as db, db:
        db.execute("BEGIN IMMEDIATE")
        auth.member_tables(db)
        token = auth.token_hash(request.cookies[auth.COOKIE])
        sessions = "sessions" if key == "owner" else "member_sessions"
        if not db.execute(f"SELECT 1 FROM {sessions} WHERE digest=? AND expires>?", (token, time.time())).fetchone():
            raise HTTPException(401)
        auth.spend_budget(db, "change-" + key, 5, int(time.time()))
        salt, digest = db.execute(f"SELECT salt,digest FROM {table} WHERE id=?", (identifier,)).fetchone()
        if not secrets.compare_digest(auth.password_hash(payload.current.get_secret_value(), salt), digest):
            db.commit()
            raise HTTPException(403, "Check your current password")
        salt = secrets.token_bytes(32)
        db.execute(f"UPDATE {table} SET salt=?,digest=?,attempts=0,retry_at=0 WHERE id=?",
                   (salt, auth.password_hash(password, salt), identifier))
        if key == "owner":
            db.execute("DELETE FROM sessions")
        else:
            db.execute("DELETE FROM member_sessions WHERE account_id=?", (key,))
    return {"signed_out": True}


@router.get("/atlas-defaults.js")
def defaults(request: Request):
    from fastapi.responses import Response
    prefs = Preferences()
    if request.state.atlas_account:
        with closing(sqlite3.connect(auth.account_path())) as db:
            prefs = read(db, request.state.atlas_account)
    from atlas.unified import available
    data = prefs.model_dump(exclude={"name", "mint"})
    data["combined"]=available(request)
    return Response("window.atlasPrefs=" + json.dumps(data), media_type="application/javascript",
                    headers={"Cross-Origin-Resource-Policy":"same-origin"})
