"""The job queue, kept in Postgres (table `jobs`), so there is nothing extra to host.

* `enqueue()` adds a job. A `dedupe_key` keeps one waiting copy (e.g. one "match this listing" job even if the
  sponsor saves five times in a minute); `delay` runs it later.
* Workers (app/worker.py) take jobs with FOR UPDATE SKIP LOCKED, so any number of workers can run side by side.
* A failed job is retried with backoff (1, 4, 9 minutes...) up to `max_attempts`, then kept as failed with its error.
* Handlers register with @handler("kind"). They get the payload and return a small dict that's logged.
"""
from __future__ import annotations

import logging
import traceback
from typing import Any, Awaitable, Callable

from psycopg import AsyncConnection

from . import db

log = logging.getLogger("roksponsor.jobs")
HANDLERS: dict[str, Callable[[dict], Awaitable[Any]]] = {}


def handler(kind: str):
    def wrap(fn):
        HANDLERS[kind] = fn
        return fn
    return wrap


async def enqueue(kind: str, payload: dict | None = None, *, dedupe_key: str | None = None, delay_s: int = 0,
                  max_attempts: int = 3, c: AsyncConnection | None = None) -> int | None:
    row = await db.one(
        """insert into jobs (kind, payload, dedupe_key, run_at, max_attempts)
           values (%s, %s, %s, now() + make_interval(secs => %s), %s)
           on conflict (dedupe_key) where dedupe_key is not null and status in ('queued', 'running') do nothing
           returning id""",
        (kind, db.J(payload or {}), dedupe_key, delay_s, max_attempts), c)
    return row["id"] if row else None


async def claim(kinds: list[str] | None = None) -> dict | None:
    return await db.one(
        """update jobs set status = 'running', locked_at = now(), attempts = attempts + 1
           where id = (select id from jobs where status = 'queued' and run_at <= now()
                         and (%(kinds)s::text[] is null or kind = any(%(kinds)s::text[]))
                       order by run_at, id for update skip locked limit 1)
           returning *""", {"kinds": kinds})


async def finish(job: dict, ok: bool, error: str | None = None) -> None:
    if ok:
        await db.run("update jobs set status = 'done', done_at = now(), last_error = null where id = %s", (job["id"],))
    elif job["attempts"] >= job["max_attempts"]:
        await db.run("update jobs set status = 'failed', done_at = now(), last_error = %s where id = %s", (error, job["id"]))
    else:
        await db.run("update jobs set status = 'queued', run_at = now() + make_interval(mins => %s), last_error = %s where id = %s",
                     (job["attempts"] ** 2, error, job["id"]))


async def run_one(kinds: list[str] | None = None) -> dict | None:
    """Take one ready job and run it. Returns the job (or None when the queue is empty)."""
    job = await claim(kinds)
    if not job:
        return None
    fn = HANDLERS.get(job["kind"])
    try:
        if not fn:
            raise RuntimeError(f"no handler for {job['kind']}")
        from .ai import gateway
        with gateway.context(job_id=job["id"]):
            out = await fn(job["payload"] or {})
        await finish(job, True)
        log.info("job %s %s done %s", job["id"], job["kind"], out if out is not None else "")
    except Exception as e:  # keep the worker alive whatever a handler does
        log.warning("job %s %s failed: %s", job["id"], job["kind"], e)
        await finish(job, False, f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"[:2000])
    return job


async def drain(max_jobs: int = 100, kinds: list[str] | None = None) -> int:
    """Run ready jobs until the queue is empty (tests and the in-API worker)."""
    n = 0
    while n < max_jobs and await run_one(kinds):
        n += 1
    return n
