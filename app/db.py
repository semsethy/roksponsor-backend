"""Postgres access. One pool per process; every write that must hold together runs in `tx()`.

Rows come back as dicts. `clean()` turns UUIDs, timestamps and decimals into JSON-friendly values, so routes can
return rows as they are. Timestamps become ISO strings, the same as Supabase's REST API gave the frontend before.
"""
from __future__ import annotations

import datetime as dt
import decimal
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .config import settings

pool: AsyncConnectionPool | None = None
_loop = None


async def open_pool(url: str | None = None) -> AsyncConnectionPool:
    """One pool per process and event loop. Serverless runtimes (Vercel) may hand a later request a new loop,
    and a pool can't be shared across loops, so it's rebuilt then."""
    global pool, _loop
    import asyncio
    loop = asyncio.get_running_loop()
    if pool is not None and (_loop is not loop or pool.closed):   # another loop, or closed by a shutdown: start again
        pool = None
    if pool is None:
        url = url or settings.database_url
        if not url:
            raise RuntimeError("DATABASE_URL is not set")
        p = AsyncConnectionPool(url, min_size=1, max_size=settings.db_pool_max, open=False,
                                kwargs={"row_factory": dict_row, "autocommit": True, "prepare_threshold": None})
        try:
            await p.open(wait=True, timeout=8)
        except Exception:
            await p.close()
            raise
        pool, _loop = p, loop
    return pool


async def close_pool() -> None:
    global pool
    if pool is not None:
        await pool.close()
        pool = None


@asynccontextmanager
async def tx() -> AsyncIterator[AsyncConnection]:
    """A transaction: everything inside commits together or not at all."""
    p = await open_pool()
    async with p.connection() as c:
        async with c.transaction():
            yield c


@asynccontextmanager
async def conn(c: AsyncConnection | None = None) -> AsyncIterator[AsyncConnection]:
    if c is not None:
        yield c
        return
    p = await open_pool()
    async with p.connection() as c2:
        yield c2


async def all(sql: str, args: Any = None, c: AsyncConnection | None = None) -> list[dict]:
    async with conn(c) as k:
        cur = await k.execute(sql, args)
        return [clean(r) for r in await cur.fetchall()] if cur.description else []


async def one(sql: str, args: Any = None, c: AsyncConnection | None = None) -> dict | None:
    rows = await all(sql, args, c)
    return rows[0] if rows else None


async def val(sql: str, args: Any = None, c: AsyncConnection | None = None) -> Any:
    r = await one(sql, args, c)
    return next(iter(r.values())) if r else None


async def run(sql: str, args: Any = None, c: AsyncConnection | None = None) -> int:
    async with conn(c) as k:
        cur = await k.execute(sql, args)
        return cur.rowcount


def J(x: Any) -> Jsonb:
    """Wrap a value for a jsonb column."""
    return Jsonb(x)


def clean(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, dt.datetime):
        return v.isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return float(v)
    return v


def describe_url(url: str) -> str:
    """Where DATABASE_URL points, without the password: user@host:port/db (for /health)."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit(url)
        return f"{u.username or '?'}@{u.hostname or '?'}:{u.port or 5432}{u.path or ''}"
    except Exception:
        return "DATABASE_URL isn't a valid postgresql:// address"


async def diagnose(url: str) -> str | None:
    """One plain connection attempt, to report the real reason a connection fails (wrong password, unknown host…)."""
    try:
        c = await AsyncConnection.connect(url, connect_timeout=6, prepare_threshold=None)
        await c.close()
        return None
    except Exception as e:
        msg = " ".join(str(e).split())[:300]
        hints = [
            ("password authentication failed", "The password in DATABASE_URL is wrong. Reset it in Supabase (Project Settings → Database) and paste the new one."),
            ("Tenant or user not found", "The user name or host doesn't match your project. Copy the Transaction pooler string again from Supabase → Connect."),
            ("could not translate host name", "The host name is wrong. Copy the Transaction pooler string again from Supabase → Connect."),
            ("Network is unreachable", "This is the IPv6-only direct address (db.<ref>.supabase.co). Use the Transaction pooler string (…pooler.supabase.com:6543)."),
            ("[YOUR-PASSWORD]", "Replace [YOUR-PASSWORD] in DATABASE_URL with your database password (without the brackets)."),
            ("invalid", "DATABASE_URL isn't a valid address. If your password has symbols like @ # / ? %, reset it to letters and numbers only, or URL-encode it."),
        ]
        for needle, hint in hints:
            if needle.lower() in msg.lower() or (needle == "[YOUR-PASSWORD]" and "YOUR-PASSWORD" in url):
                return f"{hint} ({type(e).__name__}: {msg})"
        return f"{type(e).__name__}: {msg}"
