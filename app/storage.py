"""Enhancement - the query log and session history in a database, with user accounts.

Why: the online app kept its query log only in a file on the server, which is wiped whenever the app restarts,
and anyone with the link could read every visitor's questions and use the group's one free API key. Here every
question is also saved in a database, under the account that asked it, so the record is kept and each person
sees only their own history. The log file (F10) is still written as before.

Where the database is:
  - online: a PostgreSQL database (the link is in the app's Secrets, [database] url; never in the repository);
  - on a computer: a SQLite file, logs/bizlocate.db (Git ignores logs/), so nothing has to be set up.

Tables:
  users      one row per account: the username as typed, a lower-case copy that keeps names unique, the password
             hash (scrypt with a random salt; the password itself is never stored), the role ("group" sees every
             question and has no daily limit, "user" sees only their own), when it was made and last signed in.
  questions  one row per question asked in the app: when (UTC), who, which conversation (session), the version and
             model, the question and answer, refusal, time, tokens, cost, and the full log record (JSON, the same
             record as in logs/query_log.jsonl).
  sign_ins   every sign-in attempt (name, time, success), so an account is locked for a while after repeated
             wrong passwords.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import (Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, delete, func,
                        insert, select, update)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from app.config import LOG_DIR

LOCAL_DB = LOG_DIR / "bizlocate.db"
BAHRAIN = timezone(timedelta(hours=3))        # Bahrain time (no daylight saving): the day a daily limit counts
ROLES = ("group", "user")
MIN_PASSWORD = 4
MAX_FAILED_SIGN_INS = 5                       # wrong passwords in LOCK_MINUTES before the account is locked
LOCK_MINUTES = 15
USERNAME_RULE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,38}[A-Za-z0-9]$")
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1  # about 16 MB of memory per check: slow to guess, quick for one sign-in

metadata = MetaData()
users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(40), nullable=False),
    Column("username_key", String(40), nullable=False, unique=True),
    Column("password_hash", String(200), nullable=False),
    Column("role", String(10), nullable=False),
    Column("created_at", String(25), nullable=False),
    Column("last_sign_in_at", String(25)),
)
questions = Table(
    "questions", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("asked_at", String(25), nullable=False, index=True),   # UTC, e.g. 2026-12-17T18:05:09Z
    Column("user_id", Integer, index=True),                       # empty when sign-in is off (on a computer)
    Column("username", String(40)),
    Column("session_id", String(16)),
    Column("version", String(8)),
    Column("model", String(60)),
    Column("question", Text, nullable=False),
    Column("answer", Text),
    Column("refused", Boolean),
    Column("follow_up", Boolean),
    Column("latency_s", Float),
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("cost_usd", Float),
    Column("error", Text),
    Column("record", Text),                                       # the full log record (JSON)
)
sign_ins = Table(
    "sign_ins", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username_key", String(40), nullable=False, index=True),
    Column("at", String(25), nullable=False),
    Column("success", Boolean, nullable=False),
)


class AccountError(ValueError):
    """A sign-in or sign-up problem, with a message that can be shown to the person."""


@dataclass(frozen=True)
class User:
    id: int
    username: str
    role: str

    @property
    def in_group(self) -> bool:
        return self.role == "group"


# ---------------------------------------------------------------------------- connection
def normalise_url(url: str) -> str:
    """Use the psycopg 3 driver for a PostgreSQL link (a provider gives 'postgresql://' or 'postgres://')."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def connect(url: str | None = None) -> Engine:
    """Open the database (the local SQLite file when no link is given) and create any missing table."""
    url = normalise_url(url or f"sqlite:///{LOCAL_DB.as_posix()}")
    if url.startswith("sqlite:///"):
        Path(url[len("sqlite:///"):]).parent.mkdir(parents=True, exist_ok=True)
    # pre_ping/recycle: a free online database sleeps when idle and closes old connections
    engine = create_engine(url, pool_pre_ping=True, pool_recycle=300)
    metadata.create_all(engine)
    return engine


def where(engine: Engine, server: bool = True) -> str:
    """Where the records are kept, never with the password in the link. The app's pages leave out the server's
    name (server=False); scripts/manage_users.py shows it."""
    u = engine.url
    if u.get_backend_name() == "sqlite":
        return f"SQLite file {Path(u.database or '').name}"
    return f"PostgreSQL database on {u.host}" if server else "online PostgreSQL database"


def is_local(engine: Engine) -> bool:
    """True for the SQLite file on this computer, False for the online database."""
    return engine.url.get_backend_name() == "sqlite"


# ---------------------------------------------------------------------------- time
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def bahrain_day_start(t: datetime | None = None) -> str:
    """Midnight in Bahrain at the start of the day of t (now by default), as a UTC timestamp."""
    local = (t or now_utc()).astimezone(BAHRAIN)
    return iso(local.replace(hour=0, minute=0, second=0, microsecond=0))


# ---------------------------------------------------------------------------- passwords
def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def password_matches(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


_UNUSED_HASH = hash_password(secrets.token_hex(8))   # checked for unknown names, so they take as long as real ones


# ---------------------------------------------------------------------------- accounts
def clean_username(name: str) -> str:
    return " ".join((name or "").split())


def username_key(name: str) -> str:
    return clean_username(name).casefold()


def check_new_account(username: str, password: str, role: str = "user") -> str:
    """The cleaned username, or AccountError saying what to change."""
    name = clean_username(username)
    if not USERNAME_RULE.match(name):
        raise AccountError("A username has 3 to 40 characters: letters, digits and spaces (also . _ -), "
                           "starting and ending with a letter or digit.")
    if len(password or "") < MIN_PASSWORD:
        raise AccountError(f"A password needs at least {MIN_PASSWORD} characters.")
    if len(password) > 128:
        raise AccountError("A password can have at most 128 characters.")
    if username_key(password) == name.casefold():
        raise AccountError("The password must not be the same as the username.")
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    return name


def create_user(engine: Engine, username: str, password: str, role: str = "user") -> User:
    name = check_new_account(username, password, role)
    try:
        with engine.begin() as con:
            if con.execute(select(users.c.id).where(users.c.username_key == name.casefold())).first():
                raise AccountError("That username is taken. Choose another one.")
            res = con.execute(insert(users).values(username=name, username_key=name.casefold(),
                                                   password_hash=hash_password(password), role=role,
                                                   created_at=iso(now_utc())))
            return User(int(res.inserted_primary_key[0]), name, role)
    except IntegrityError:                     # two sign-ups with the same name at the same moment
        raise AccountError("That username is taken. Choose another one.") from None


def failed_sign_ins(engine: Engine, username: str, minutes: int = LOCK_MINUTES) -> int:
    since = iso(now_utc() - timedelta(minutes=minutes))
    with engine.connect() as con:
        return int(con.execute(select(func.count()).select_from(sign_ins).where(
            sign_ins.c.username_key == username_key(username), sign_ins.c.success.is_(False),
            sign_ins.c.at >= since)).scalar_one())


def sign_in(engine: Engine, username: str, password: str) -> User:
    key = username_key(username)
    if failed_sign_ins(engine, key) >= MAX_FAILED_SIGN_INS:
        raise AccountError(f"Too many wrong passwords for this account. Wait {LOCK_MINUTES} minutes and try again.")
    with engine.connect() as con:
        row = con.execute(select(users).where(users.c.username_key == key)).first()
    ok = password_matches(password or "", row.password_hash if row else _UNUSED_HASH) and row is not None
    with engine.begin() as con:
        con.execute(insert(sign_ins).values(username_key=key[:40], at=iso(now_utc()), success=ok))
        if ok:
            con.execute(update(users).where(users.c.id == row.id).values(last_sign_in_at=iso(now_utc())))
    if not ok:
        raise AccountError("Wrong username or password.")
    return User(int(row.id), row.username, row.role)


def get_user(engine: Engine, username: str) -> User | None:
    with engine.connect() as con:
        row = con.execute(select(users).where(users.c.username_key == username_key(username))).first()
    return User(int(row.id), row.username, row.role) if row else None


def set_password(engine: Engine, username: str, password: str) -> None:
    user = get_user(engine, username)
    if user is None:
        raise AccountError(f"There is no account called {clean_username(username)!r}.")
    check_new_account(user.username, password, user.role)
    with engine.begin() as con:
        con.execute(update(users).where(users.c.id == user.id).values(password_hash=hash_password(password)))


def set_role(engine: Engine, username: str, role: str) -> None:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    user = get_user(engine, username)
    if user is None:
        raise AccountError(f"There is no account called {clean_username(username)!r}.")
    with engine.begin() as con:
        con.execute(update(users).where(users.c.id == user.id).values(role=role))


def delete_user(engine: Engine, username: str) -> int:
    """Delete an account and every question it asked (for example when its owner asks). Returns the questions deleted."""
    user = get_user(engine, username)
    if user is None:
        raise AccountError(f"There is no account called {clean_username(username)!r}.")
    with engine.begin() as con:
        n = con.execute(delete(questions).where(questions.c.user_id == user.id)).rowcount
        con.execute(delete(sign_ins).where(sign_ins.c.username_key == username_key(user.username)))
        con.execute(delete(users).where(users.c.id == user.id))
    return int(n or 0)


def list_users(engine: Engine) -> list[dict]:
    """Every account with its role, dates and number of questions (no password hashes)."""
    counts = (select(questions.c.user_id, func.count().label("questions")).group_by(questions.c.user_id).subquery())
    stmt = (select(users.c.username, users.c.role, users.c.created_at, users.c.last_sign_in_at,
                   func.coalesce(counts.c.questions, 0).label("questions"))
            .select_from(users.outerjoin(counts, counts.c.user_id == users.c.id)).order_by(users.c.id))
    with engine.connect() as con:
        return [dict(r._mapping) for r in con.execute(stmt)]


# ---------------------------------------------------------------------------- questions (the log in the database)
def _clean(value, size: int | None = None) -> str | None:
    """Text the database can keep: PostgreSQL refuses the NUL character, and a short column refuses longer text."""
    if value is None:
        return None
    text = str(value).replace("\x00", "")
    return text[:size] if size else text


def _question_values(record: dict, user: User | None, asked_at: datetime | None) -> dict:
    return dict(asked_at=iso(asked_at or now_utc()), user_id=user.id if user else None,
                username=user.username if user else None, session_id=_clean(record.get("session_id"), 16),
                version=_clean(record.get("version"), 8), model=_clean(record.get("model"), 60),
                question=_clean(record.get("question")) or "", answer=_clean(record.get("answer")),
                refused=bool(record.get("refused")), follow_up=bool(record.get("follow_up")),
                latency_s=record.get("latency_s"), input_tokens=record.get("input_tokens"),
                output_tokens=record.get("output_tokens"), cost_usd=record.get("cost_usd"),
                error=_clean(record.get("error")), record=json.dumps(record, ensure_ascii=False))   # JSON escapes NUL


def save_question(engine: Engine, record: dict, user: User | None = None, asked_at: datetime | None = None) -> None:
    """Save one log record (Answer.log_record) under the account that asked it."""
    with engine.begin() as con:
        con.execute(insert(questions).values(**_question_values(record, user, asked_at)))


def question_rows(engine: Engine, user: User | None = None) -> list[dict]:
    """Saved questions, oldest first: only this account's when a user is given, otherwise all of them."""
    stmt = select(questions).order_by(questions.c.id)
    if user is not None:
        stmt = stmt.where(questions.c.user_id == user.id)
    with engine.connect() as con:
        rows = [dict(r._mapping) for r in con.execute(stmt)]
    for r in rows:
        try:
            r["record"] = json.loads(r["record"]) if r["record"] else {}
        except json.JSONDecodeError:
            r["record"] = {}
    return rows


def count_questions(engine: Engine, since: str, user: User | None = None, role: str | None = None) -> int:
    """Questions asked since a UTC timestamp: by one account, by every account with a role, or in total."""
    source, conditions = questions, [questions.c.asked_at >= since]
    if user is not None:
        conditions.append(questions.c.user_id == user.id)
    if role is not None:
        source = questions.join(users, users.c.id == questions.c.user_id)
        conditions.append(users.c.role == role)
    with engine.connect() as con:
        return int(con.execute(select(func.count()).select_from(source).where(*conditions)).scalar_one())


def import_log_file(engine: Engine, records: list[dict]) -> int:
    """Copy the records of the log file into an empty database (the questions asked before it existed).
    Their time is the record's own timestamp (the computer's local time). Returns how many were copied."""
    with engine.connect() as con:
        if con.execute(select(func.count()).select_from(questions)).scalar_one():
            return 0
    rows = []
    for rec in records:
        if not rec.get("question"):
            continue
        try:
            asked = datetime.fromisoformat(rec.get("timestamp", "")).astimezone(timezone.utc)
        except (TypeError, ValueError):
            asked = None
        rows.append(_question_values(rec, None, asked))
    if rows:
        with engine.begin() as con:
            con.execute(insert(questions), rows)       # one statement for all of them
    return len(rows)
