"""One transaction owns one customer's state. No transaction spans an AI request."""

import asyncio
import hashlib
import os
import secrets
import sys
import time
from contextlib import asynccontextmanager
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import load_dotenv
from sqlalchemy import (
    JSON,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    select,
    text,
    update,
)
from sqlalchemy.event import listens_for
from sqlalchemy.ext.asyncio import create_async_engine

from .errors import Problem

BASE = Path(__file__).resolve().parents[2]
load_dotenv(BASE / ".env")
PRODUCTION = os.getenv("APP_ENV") == "production"
URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./twiggy.sqlite3")
if PRODUCTION and not URL.startswith(("postgresql", "postgres:")):
    raise RuntimeError("Set DATABASE_URL to a PostgreSQL database.")
if URL.startswith(("postgresql://", "postgres://")):
    URL = "postgresql+psycopg://" + URL.split("://", 1)[1]
if sys.platform == "win32" and URL.startswith("postgresql"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
sqlite = URL.startswith("sqlite")
engine = create_async_engine(
    URL,
    pool_pre_ping=True,
    hide_parameters=True,
    **({} if sqlite else {"pool_size": 12, "max_overflow": 8}),
)
if sqlite:

    @listens_for(engine.sync_engine, "connect")
    def pragmas(db, _):
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")


meta = MetaData()
users = Table(
    "accounts",
    meta,
    Column("id", String(48), primary_key=True),
    Column("email", String(254), unique=True),
    Column("password_hash", String),
    Column("google_sub", String(255), unique=True, index=True),
    Column("expires", Float, index=True),
    Column("state", JSON, nullable=False),
)
google_flows = Table(
    "google_flows",
    meta,
    Column("digest", String(64), primary_key=True),
    Column("expires", Float, nullable=False, index=True),
)


def owner():
    return Column("owner", ForeignKey("accounts.id", ondelete="CASCADE"), index=True, nullable=False)


tokens = Table(
    "credentials",
    meta,
    Column("digest", String(64), primary_key=True),
    owner(),
    Column("id", String(48), nullable=False, unique=True),
    Column("kind", String, nullable=False),
    Column("created", Float, nullable=False),
    Column("expires", Float, index=True, nullable=False),
)
order_mail = Table(
    "order_mail",
    meta,
    Column("id", String(64), primary_key=True),
    owner(),
    Column("order_id", String(48), nullable=False),
    Column("event", String(16), nullable=False),
    Column("due", Float, nullable=False, index=True),
    Column("attempts", Integer, nullable=False),
)
requests = Table(
    "operations",
    meta,
    owner(),
    Column("id", String(128), primary_key=True),
    Column("fingerprint", String(64)),
    Column("created", Float),
    Column("result", JSON, nullable=False),
)
# Operation IDs include the owner's digest to isolate identical client IDs.
allowances = Table(
    "allowances",
    meta,
    Column("scope", String, primary_key=True),
    Column("spent", Integer, nullable=False),
)
restaurants = Table(
    "restaurants",
    meta,
    Column("id", String, primary_key=True),
    Column("city", String, index=True),
    Column("data", JSON),
)
dishes = Table(
    "dishes",
    meta,
    Column("id", String, primary_key=True),
    Column("restaurant_id", ForeignKey("restaurants.id"), index=True),
    Column("data", JSON),
)
Index("uq_menu_dish_name", dishes.c.restaurant_id, text("lower(trim(data ->> 'name'))"), unique=True)


def new_id():
    return secrets.token_urlsafe(20)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def initial(profile):
    return {"profile": profile, "conversation_id": new_id(), "messages": [], "revision": 0}


@lru_cache
def secret_key():
    key = os.getenv("AI_ENCRYPTION_KEY")
    if key:
        Fernet(key.encode())
        return key.encode()
    if PRODUCTION:
        raise RuntimeError("Set AI_ENCRYPTION_KEY outside the database")
    path = BASE / ".local" / "key"
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with path.open("xb") as f:
            f.write(Fernet.generate_key())
    return path.read_bytes().strip()


@asynccontextmanager
async def transaction():
    async with engine.begin() as conn:
        if sqlite:
            await conn.exec_driver_sql("BEGIN IMMEDIATE")
        yield conn


@asynccontextmanager
async def account_tx(uid):
    async with transaction() as conn:
        row = (
            await conn.execute(
                select(users.c.state, users.c.expires).where(users.c.id == uid).with_for_update()
            )
        ).first()
        if not row or (row.expires and row.expires <= time.time()):
            raise Problem("UNAUTHORIZED", "Sign in again.", 401)
        state = deepcopy(row.state)
        yield conn, state
        if state != row.state:
            await conn.execute(update(users).where(users.c.id == uid).values(state=state))


@asynccontextmanager
async def locked(uid):
    async with account_tx(uid) as (_, state):
        yield state


async def snapshot(uid):
    async with engine.connect() as conn:
        value = await conn.scalar(select(users.c.state).where(users.c.id == uid))
        if value is None:
            raise Problem("UNAUTHORIZED", "Sign in again.", 401)
        return value


async def reserve_tokens(scope, amount):
    budget = int(os.getenv("EVAL_TOKEN_BUDGET" if scope == "evaluation" else "AI_TOKEN_BUDGET", "0"))
    if budget < amount or amount <= 0:
        raise Problem("QUOTA_EXCEEDED", "The operator must configure a sufficient token allowance.", 429)
    async with transaction() as conn:
        row = await conn.execute(
            update(allowances)
            .where(allowances.c.scope == scope, allowances.c.spent <= budget - amount)
            .values(spent=allowances.c.spent + amount)
        )
        if not row.rowcount:
            raise Problem("QUOTA_EXCEEDED", "The inference allowance has been consumed.", 429)


async def cleanup():
    async with transaction() as conn:
        now = time.time()
        await conn.execute(delete(tokens).where(tokens.c.expires < now))
        await conn.execute(delete(google_flows).where(google_flows.c.expires < now))
        await conn.execute(delete(users).where(users.c.expires < now))
        await conn.execute(delete(requests).where(requests.c.created < now - 7 * 86400))
