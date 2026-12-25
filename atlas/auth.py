"""Opt-in local workspace authentication for the local Atlas workspace."""
from argparse import ArgumentParser
from contextlib import closing
from getpass import GetPassWarning, getpass
from hashlib import scrypt, sha256
from hmac import compare_digest
from pathlib import Path
import os
import re
import secrets
import sqlite3
import time
import warnings

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse, RedirectResponse

router = APIRouter(prefix="/api/auth")
COOKIE = "atlas_session"
SESSION_AGE = 12 * 60 * 60
ATTEMPT_WINDOW = 5 * 60


def account_path():
    return Path(os.environ.get("ATLAS_DATA_DIR", "data")).resolve() / "local-account.sqlite3"


def password_hash(password, salt):
    return scrypt(password.encode("utf-8"), salt=salt, n=2**16, r=8, p=2, maxmem=128 * 1024**2)


def setup(email, password):
    email = email.strip().casefold()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254:
        raise ValueError("Enter a valid email address.")
    if not 12 <= len(password) <= 128:
        raise ValueError("Use a password with 12–128 characters.")
    path = account_path()
    if not (path.parent / "real.sqlite3").is_file():
        raise ValueError("The existing Imported database must be present in the Atlas data directory.")
    salt = secrets.token_bytes(32)
    digest = password_hash(password, salt)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""CREATE TABLE IF NOT EXISTS account
            (id INTEGER PRIMARY KEY CHECK (id = 1), email TEXT NOT NULL,
             salt BLOB NOT NULL, digest BLOB NOT NULL,
             attempts INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0)""")
        connection.execute("""CREATE TABLE IF NOT EXISTS sessions
            (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL)""")
        if connection.execute("SELECT 1 FROM account WHERE id=1").fetchone():
            raise ValueError("A local account already exists.")
        connection.execute("INSERT INTO account (id,email,salt,digest) VALUES (1,?,?,?)", (email,salt,digest))


def reset_password(password, member_email=None):
    if not 12 <= len(password) <= 128:
        raise ValueError("Use a password with 12–128 characters.")
    path = account_path()
    if not path.is_file():
        raise ValueError("No local Atlas account exists in this data directory.")
    salt = secrets.token_bytes(32)
    digest = password_hash(password, salt)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if member_email is not None:
            member_tables(connection)
            row = connection.execute("SELECT id,email FROM member_accounts WHERE email=?",
                                     (member_email.strip().casefold(),)).fetchone()
            if not row:
                raise ValueError("No additional Atlas account matches that email.")
            connection.execute("UPDATE member_accounts SET salt=?,digest=?,attempts=0,retry_at=0 WHERE id=?",
                               (salt,digest,row[0]))
            connection.execute("DELETE FROM member_sessions WHERE account_id=?", (row[0],))
            return row[1]
        result = connection.execute(
            "UPDATE account SET salt=?, digest=?, attempts=0, retry_at=0 WHERE id=1", (salt, digest)
        )
        if result.rowcount != 1:
            raise ValueError("No local Atlas account exists in this data directory.")
        connection.execute("DELETE FROM sessions")
        return connection.execute("SELECT email FROM account WHERE id=1").fetchone()[0]


def token_hash(token):
    return sha256(token.encode("utf-8")).hexdigest()


def session_account(request):
    token = request.cookies.get(COOKIE)
    if not token or len(token) != 43 or not account_path().is_file():
        return None
    with closing(sqlite3.connect(account_path())) as connection:
        digest = token_hash(token)
        now = int(time.time())
        if connection.execute("SELECT 1 FROM sessions WHERE digest=? AND expires>?", (digest, now)).fetchone():
            return "owner"
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='member_sessions'").fetchone():
            row = connection.execute("SELECT account_id FROM member_sessions WHERE digest=? AND expires>? ", (digest, now)).fetchone()
            return row[0] if row else None
        return None


def member_tables(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS member_accounts
        (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, salt BLOB NOT NULL, digest BLOB NOT NULL,
         attempts INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS member_sessions
        (digest TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES member_accounts(id), expires INTEGER NOT NULL)""")
    connection.execute("""CREATE TABLE IF NOT EXISTS auth_budget
        (action TEXT PRIMARY KEY, attempts INTEGER NOT NULL, retry_at INTEGER NOT NULL)""")


def spend_budget(connection, action, limit, now):
    attempts, retry_at = connection.execute(
        "SELECT attempts,retry_at FROM auth_budget WHERE action=?", (action,)).fetchone() or (0, 0)
    if retry_at <= now:
        attempts, retry_at = 0, now + ATTEMPT_WINDOW
    if attempts >= limit:
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.",
                            headers={"Retry-After": str(retry_at - now)})
    connection.execute("INSERT OR REPLACE INTO auth_budget VALUES (?,?,?)", (action, attempts + 1, retry_at))


def revoke(connection, token):
    if token:
        digest = token_hash(token)
        connection.execute("DELETE FROM sessions WHERE digest=?", (digest,))
        connection.execute("DELETE FROM member_sessions WHERE digest=?", (digest,))


def check_action(request):
    if request.headers.get("x-atlas-auth") != "1":
        raise HTTPException(403, "Invalid Atlas form request.")


def is_secure(request):
    return request.url.scheme == "https"


class Credentials(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=128)


@router.get("/status")
def status(request: Request):
    enabled = account_path().is_file()
    account = session_account(request) if enabled else None
    result = {"enabled": enabled, "signed_in": account is not None}
    if account and account != "owner":
        result["profile"] = account
    return result


def local_auth(request):
    check_action(request)
    if not account_path().is_file():
        raise HTTPException(409, "Set up the workspace owner account first.")
    secure = is_secure(request)
    client = request.client.host if request.client else None
    if not secure and (client not in {"127.0.0.1", "::1"} or request.url.hostname not in {"localhost","127.0.0.1","::1"}):
        raise HTTPException(403, "Sign in using HTTPS or Atlas on this computer.")
    return secure


def start_session(connection, request, response, secure, account, now):
    for table in ("sessions", "member_sessions"):
        connection.execute(f"DELETE FROM {table} WHERE expires<=?", (now,))
    revoke(connection, request.cookies.get(COOKIE))
    token = secrets.token_urlsafe(32)
    if account == "owner":
        connection.execute("INSERT INTO sessions VALUES (?,?)", (token_hash(token), now + SESSION_AGE))
    else:
        connection.execute("INSERT INTO member_sessions VALUES (?,?,?)",
                           (token_hash(token), account, now + SESSION_AGE))
    connection.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_AGE, httponly=True, secure=secure, samesite="strict")
    return {"signed_in": True}


@router.post("/signup", status_code=201)
def signup(credentials: Credentials, request: Request, response: Response):
    secure = local_auth(request)
    email = credentials.email.strip().casefold()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(credentials.password) < 12:
        raise HTTPException(422, "Enter a valid email and use at least 12 password characters.")
    with closing(sqlite3.connect(account_path())) as connection:
        connection.execute("BEGIN IMMEDIATE")
        member_tables(connection)
        now = int(time.time())
        spend_budget(connection, "signup", 5, now)
        if (connection.execute("SELECT 1 FROM account WHERE email=?", (email,)).fetchone()
                or connection.execute("SELECT 1 FROM member_accounts WHERE email=?", (email,)).fetchone()):
            connection.commit()
            raise HTTPException(409, "This email is already registered. Sign in instead.")
        account = secrets.token_hex(16)
        salt = secrets.token_bytes(32)
        connection.execute("INSERT INTO member_accounts (id,email,salt,digest) VALUES (?,?,?,?)",
                           (account,email,salt,password_hash(credentials.password,salt)))
        return start_session(connection,request,response,secure,account,now)


@router.post("/login")
def login(credentials: Credentials, request: Request, response: Response):
    secure = local_auth(request)
    email = credentials.email.strip().casefold()
    with closing(sqlite3.connect(account_path())) as connection:
        connection.execute("BEGIN IMMEDIATE")
        member_tables(connection)
        now = int(time.time())
        owner = connection.execute("SELECT email,salt,digest,attempts,retry_at FROM account WHERE id=1").fetchone()
        member = connection.execute("SELECT id,salt,digest,attempts,retry_at FROM member_accounts WHERE email=?", (email,)).fetchone()
        account, table = ("owner","account") if not member else (member[0],"member_accounts")
        _, salt, expected, attempts, retry_at = member or owner
        known = bool(member) or compare_digest(owner[0].encode(),email.encode())
        if known and attempts >= 5 and retry_at > now:
            raise HTTPException(429, "Too many attempts. Try again in a few minutes.",
                                headers={"Retry-After": str(retry_at - now)})
        if not known:
            spend_budget(connection,"unknown-login",20,now)
        candidate = password_hash(credentials.password,salt)
        identifier = 1 if account == "owner" else account
        if not (known and compare_digest(candidate,expected)):
            if known:
                attempts = attempts + 1 if retry_at > now else 1
                retry_at = retry_at if retry_at > now else now + ATTEMPT_WINDOW
                connection.execute(f"UPDATE {table} SET attempts=?,retry_at=? WHERE id=?", (attempts,retry_at,identifier))
            connection.commit()
            raise HTTPException(401, "Email or password is incorrect.")
        connection.execute(f"UPDATE {table} SET attempts=0,retry_at=0 WHERE id=?", (identifier,))
        return start_session(connection,request,response,secure,account,now)


@router.post("/logout")
def logout(request: Request, response: Response):
    check_action(request)
    token = request.cookies.get(COOKIE)
    if token and account_path().is_file():
        with closing(sqlite3.connect(account_path())) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            member_tables(connection)
            revoke(connection, token)
    response.delete_cookie(COOKIE, httponly=True, secure=is_secure(request), samesite="strict")
    return {"signed_in": False}


async def protect_workspace(request, call_next):
    path = request.url.path
    public = (path in {
        "/atlas-theme.css", "/login", "/login/", "/login/index.html",
        "/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout", "/api/auth/signup",
    } or re.fullmatch(r"/login/assets/[a-zA-Z0-9_-]+\.(?:js|css|svg)", path)
        or re.fullmatch(r"/login-media/(?:landscape|mobile)\.(?:mp4|jpg)", path))
    if not public:
        from starlette.concurrency import run_in_threadpool
        request.state.atlas_account = await run_in_threadpool(session_account, request)
    if not public and account_path().is_file() and not request.state.atlas_account:
        response = (JSONResponse({"detail": "Sign in to Atlas."}, status_code=401)
                    if path.startswith("/api/") else RedirectResponse("/login/", status_code=303))
    else:
        response = await call_next(request)
    if not public or path.startswith("/api/auth/") or path in {"/login", "/login/", "/login/index.html"}:
        response.headers["Cache-Control"] = "no-store"
    return response


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", choices=["setup", "reset-password"], default="setup")
    parser.add_argument("--member", action="store_true", help="Reset an additional account by email.")
    args = parser.parse_args()
    if args.member and args.action != "reset-password":
        parser.error("--member requires reset-password")
    try:
        email = input("Atlas account email: ") if args.action == "setup" or args.member else None
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("New password (12 or more characters, hidden): ")
            if password != getpass("Confirm password (hidden): "):
                raise ValueError("Passwords do not match.")
        if args.action == "reset-password":
            email = reset_password(password, email if args.member else None)
            print(f"Atlas password reset. Sign in as {email}.")
        else:
            setup(email, password)
            print("Local account enabled. Open /login/ to sign in.")
    except GetPassWarning:
        raise SystemExit("Open an interactive CMD window to enter the password privately.")
    except (ValueError, OSError, sqlite3.Error) as error:
        raise SystemExit(str(error))
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("\nCancelled.")


if __name__ == "__main__":
    main()
