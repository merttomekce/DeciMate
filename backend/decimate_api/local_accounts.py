from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import scrypt, sha256
from hmac import compare_digest
from pathlib import Path
from secrets import token_bytes, token_hex, token_urlsafe
import sqlite3
from time import time
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool

from .activity import record_activity, setup_activity
from .model_connection.config import is_loopback
from .model_connection.sessions import COOKIE_NAME as MODEL_COOKIE, VISION_COOKIE

ACCOUNT_COOKIE = "decimate_account"
SESSION_AGE = 7 * 24 * 60 * 60
SETUP_AGE = 60 * 60


class Credentials(BaseModel):
    username: Annotated[str, StringConstraints(
        strip_whitespace=True, to_lower=True, min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$",
    )]
    password: Annotated[SecretStr, Field(min_length=8, max_length=128)]


class AdminSetup(Credentials):
    code: Annotated[SecretStr, Field(min_length=43, max_length=43)]


class LocalAccount(BaseModel):
    id: str
    username: str
    admin: bool = False


class ManagedAccount(LocalAccount):
    enabled: bool
    active_sessions: int
    last_sign_in: datetime | None = None


class AccountStatus(BaseModel):
    available: bool = True
    account: LocalAccount | None = None


@dataclass(frozen=True)
class AccountSession:
    id: str
    account: LocalAccount


def workspace_owner(session: AccountSession | None) -> str:
    return session.account.id if session else ""


def is_local_request(request: Request) -> bool:
    return is_loopback(request.url.hostname or "") and request.client is not None and is_loopback(request.client.host)


def require_local_request(request: Request) -> None:
    if not is_local_request(request):
        raise HTTPException(403, "Local accounts are only available on this device.")
    origin = request.headers.get("origin")
    if origin is not None:
        try:
            parsed = urlsplit(origin)
        except ValueError:
            raise HTTPException(403, "Request origin is invalid.") from None
        if (parsed.scheme, parsed.netloc) != (request.url.scheme, request.url.netloc):
            raise HTTPException(403, "Open the account controls from the DeciMate origin.")


def session_id(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def password_digest(password: SecretStr, salt: bytes) -> bytes:
    return scrypt(password.get_secret_value().encode(), salt=salt, n=32768, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


class LocalAccounts:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def database(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.database() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, salt BLOB NOT NULL, password_hash BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS account_sessions (
                    id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id), expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_setup (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1), username TEXT NOT NULL,
                    code_hash TEXT NOT NULL, expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS ix_account_sessions_account ON account_sessions (account_id, expires_at);
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {column[1] for column in db.execute("PRAGMA table_info(accounts)")}
            if "admin" not in columns:
                db.execute("ALTER TABLE accounts ADD COLUMN admin INTEGER NOT NULL DEFAULT 0")
            if "enabled" not in columns:
                db.execute("ALTER TABLE accounts ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
            setup_activity(db)

    def register(self, credentials: Credentials) -> LocalAccount:
        account = LocalAccount(id=token_hex(16), username=credentials.username)
        salt = token_bytes(16)
        digest = password_digest(credentials.password, salt)
        try:
            with self.database() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM admin_setup WHERE username = ? AND expires_at > ?", (
                    account.username, int(time()),
                )).fetchone():
                    raise HTTPException(409, "That username is reserved for administrator setup.")
                db.execute("INSERT INTO accounts (id, username, salt, password_hash) VALUES (?, ?, ?, ?)", (account.id, account.username, salt, digest))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That username is already taken.") from None
        return account

    def prepare_admin_setup(self, username: str) -> str:
        code = token_urlsafe(32)
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM accounts WHERE admin = 1 OR username = ?", (username,)).fetchone():
                raise ValueError("An administrator or that username already exists. Grant an existing account from the server.")
            db.execute("INSERT OR REPLACE INTO admin_setup VALUES (1, ?, ?, ?)", (username, session_id(code), int(time()) + SETUP_AGE))
            record_activity(db, "admin", "Administrator setup prepared", 201)
        return code

    def activate_admin(self, payload: AdminSetup) -> LocalAccount:
        account = LocalAccount(id=token_hex(16), username=payload.username, admin=True)
        salt = token_bytes(16)
        digest = password_digest(payload.password, salt)
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            setup = db.execute("SELECT code_hash FROM admin_setup WHERE username = ? AND expires_at > ?", (
                account.username, int(time()),
            )).fetchone()
            if setup is None or not compare_digest(setup[0], session_id(payload.code.get_secret_value())):
                raise HTTPException(403, "This setup link is invalid or expired. Ask the local operator to generate a new link.")
            if db.execute("SELECT 1 FROM accounts WHERE admin = 1 OR username = ?", (account.username,)).fetchone():
                raise HTTPException(409, "An administrator or this username already exists.")
            db.execute("INSERT INTO accounts (id, username, salt, password_hash, admin) VALUES (?, ?, ?, ?, 1)", (
                account.id, account.username, salt, digest,
            ))
            db.execute("DELETE FROM admin_setup")
        return account

    def login(self, credentials: Credentials) -> LocalAccount:
        with self.database() as db:
            row = db.execute(
                "SELECT id, salt, password_hash, admin, enabled FROM accounts WHERE username = ?", (credentials.username,),
            ).fetchone()
        account_id, salt, expected, admin, enabled = row or ("", bytes(16), bytes(32), False, False)
        valid_password = compare_digest(password_digest(credentials.password, salt), expected)
        if not account_id or not valid_password or not enabled:
            raise HTTPException(401, "Username or password is incorrect.")
        return LocalAccount(id=account_id, username=credentials.username, admin=bool(admin))

    def issue(self, account: LocalAccount, previous: AccountSession | None) -> str:
        token = token_urlsafe(32)
        current_time = int(time())
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM accounts WHERE id = ? AND enabled = 1", (account.id,)).fetchone():
                raise HTTPException(401, "This account is unavailable.")
            db.execute("DELETE FROM account_sessions WHERE expires_at <= ?", (current_time,))
            if previous:
                db.execute("DELETE FROM account_sessions WHERE id = ?", (previous.id,))
            db.execute("INSERT INTO account_sessions VALUES (?, ?, ?)", (session_id(token), account.id, current_time + SESSION_AGE))
        return token

    def current(self, request: Request) -> AccountSession | None:
        token = request.cookies.get(ACCOUNT_COOKIE)
        if not token or not is_local_request(request):
            return None
        identifier = session_id(token)
        with self.database() as db:
            row = db.execute(
                "SELECT accounts.id, username, admin FROM account_sessions JOIN accounts ON accounts.id = account_id "
                "WHERE account_sessions.id = ? AND expires_at > ? AND enabled = 1", (identifier, int(time())),
            ).fetchone()
        if row is None:
            return None
        request.state.audit_actor = row[0]
        return AccountSession(identifier, LocalAccount(id=row[0], username=row[1], admin=bool(row[2])))

    def owner(self, request: Request) -> str:
        session = self.current(request)
        if session:
            require_local_request(request)
        return workspace_owner(session)

    def revoke(self, session: AccountSession) -> None:
        with self.database() as db:
            db.execute("DELETE FROM account_sessions WHERE id = ?", (session.id,))


    def set_admin(self, username: str, *, admin: bool) -> bool:
        with self.database() as db:
            row = db.execute(
                "UPDATE accounts SET admin = ? WHERE username = ? AND enabled = 1 RETURNING id", (admin, username),
            ).fetchone()
            if row:
                record_activity(db, "admin", "Administrator granted" if admin else "Administrator revoked", 200, target=row[0])
            return row is not None

    def list_managed(
        self, offset: int, query: str = "", state: Literal["all", "enabled", "disabled", "admin"] = "all",
    ) -> list[ManagedAccount]:
        with self.database() as db:
            rows = db.execute(
                """
                SELECT a.id, a.username, a.admin, a.enabled, COUNT(s.id), (
                    SELECT MAX(at) FROM activity
                    WHERE actor_id = a.id AND action IN ('Sign in', 'Account created', 'Administrator setup') AND outcome = 'ok'
                )
                FROM accounts a LEFT JOIN account_sessions s ON s.account_id = a.id AND s.expires_at > ?
                WHERE instr(a.username, ?) > 0 AND CASE ?
                    WHEN 'enabled' THEN a.enabled = 1
                    WHEN 'disabled' THEN a.enabled = 0
                    WHEN 'admin' THEN a.admin = 1
                    ELSE 1 END
                GROUP BY a.id ORDER BY a.username LIMIT 51 OFFSET ?
                """, (int(time()), query, state, offset),
            ).fetchall()
        return [
            ManagedAccount(
                id=account_id, username=username, admin=bool(admin), enabled=bool(enabled), active_sessions=count,
                last_sign_in=datetime.fromtimestamp(last_sign_in, UTC) if last_sign_in is not None else None,
            )
            for account_id, username, admin, enabled, count, last_sign_in in rows
        ]

    def _update_access(self, account_id: str, enabled: bool | None) -> list[str]:
        with self.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT admin FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Account not found.")
            if row[0]:
                raise HTTPException(409, "Manage administrator access from the server.")
            if enabled is not None:
                db.execute("UPDATE accounts SET enabled = ? WHERE id = ?", (enabled, account_id))
            if enabled:
                return []
            sessions = db.execute("SELECT id FROM account_sessions WHERE account_id = ?", (account_id,)).fetchall()
            db.execute("DELETE FROM account_sessions WHERE account_id = ?", (account_id,))
            return [row[0] for row in sessions]

    def set_enabled(self, account_id: str, enabled: bool) -> list[str]:
        return self._update_access(account_id, enabled)

    def revoke_sessions(self, account_id: str) -> list[str]:
        return self._update_access(account_id, None)


def local_account_router(accounts: LocalAccounts, reset_models: Callable[[str], None]) -> APIRouter:
    router = APIRouter(prefix="/api/account", tags=["local account"])

    @router.get("/session")
    def status(request: Request, response: Response) -> AccountStatus:
        response.headers["Cache-Control"] = "no-store"
        if not is_local_request(request):
            return AccountStatus(available=False)
        require_local_request(request)
        session = accounts.current(request)
        return AccountStatus(account=session.account if session else None)

    def reset_model_session(request: Request, response: Response, previous: AccountSession | None) -> None:
        if previous:
            reset_models(previous.id)
        for name in (MODEL_COOKIE, VISION_COOKIE):
            response.delete_cookie(
                name, path="/api", httponly=True, samesite="strict", secure=request.url.scheme == "https",
            )

    async def sign_in(request: Request, response: Response, account: LocalAccount) -> AccountStatus:
        previous = await run_in_threadpool(accounts.current, request)
        token = await run_in_threadpool(accounts.issue, account, previous)
        request.state.audit_actor = account.id
        response.headers["Cache-Control"] = "no-store"
        response.set_cookie(
            ACCOUNT_COOKIE, token, max_age=SESSION_AGE, path="/api", httponly=True, samesite="strict",
            secure=request.url.scheme == "https",
        )
        reset_model_session(request, response, previous)
        return AccountStatus(account=account)

    async def account_input(request: Request) -> bytes:
        require_local_request(request)
        body = await request.body()
        if len(body) > 2048:
            raise HTTPException(413, "Account input is too large.")
        return body

    async def authenticate(
        request: Request, response: Response, verify: Callable[[Credentials], LocalAccount],
    ) -> AccountStatus:
        body = await account_input(request)
        try:
            credentials = Credentials.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Use a valid username and a password of 8 to 128 characters.") from None
        account = await run_in_threadpool(verify, credentials)
        return await sign_in(request, response, account)

    @router.post("/admin-setup", status_code=201)
    async def admin_setup(request: Request, response: Response) -> AccountStatus:
        body = await account_input(request)
        try:
            payload = AdminSetup.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Use the local setup link and choose a password of 8 to 128 characters.") from None
        account = await run_in_threadpool(accounts.activate_admin, payload)
        return await sign_in(request, response, account)

    @router.post("/register", status_code=201)
    async def register(request: Request, response: Response) -> AccountStatus:
        return await authenticate(request, response, accounts.register)

    @router.post("/login")
    async def login(request: Request, response: Response) -> AccountStatus:
        return await authenticate(request, response, accounts.login)

    @router.post("/logout")
    async def logout(request: Request, response: Response) -> AccountStatus:
        require_local_request(request)
        session = await run_in_threadpool(accounts.current, request)
        if session:
            await run_in_threadpool(accounts.revoke, session)
        response.headers["Cache-Control"] = "no-store"
        response.delete_cookie(ACCOUNT_COOKIE, path="/api", httponly=True, samesite="strict", secure=request.url.scheme == "https")
        reset_model_session(request, response, session)
        return AccountStatus()

    return router
