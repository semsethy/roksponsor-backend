"""The worker: runs queued jobs and the schedule. Start it with `python -m app.worker` (a second service next to the
API), or set WORKER_IN_API=true to run it inside the API process on small deployments.

Schedule (each one just queues a job, so several workers never double up):
    every 30 s   deliver_notifications   emails for new requests and answers (services/mail.py)
    every hour   refunds                 one reminder after 5 days, then the request back (and credits) after 14
    every hour   follow_up_scan          quiet requests → follow-up drafts for the organizer's OK
    every 6 h    rematch                 re-run matching for listings (new events appear, old ones close)
"""
from __future__ import annotations

import asyncio
import logging
import signal
import time

from . import db, jobs
from .agents import followup, matching, screening  # noqa: F401  (registers their job handlers)
from .jobs import handler
from .services import mail, money

log = logging.getLogger("roksponsor.worker")

SCHEDULE = [("deliver_notifications", 30), ("refunds", 3600), ("follow_up_scan", 3600), ("rematch", 6 * 3600)]


@handler("deliver_notifications")
async def deliver(payload: dict):
    return await mail.deliver_notifications()


@handler("refunds")
async def refunds(payload: dict):
    """Requests not opened: one reminder to the sponsor after 5 days, then back to the organizer (and refunded) after 14."""
    from .services import offers
    from .services.common import setting
    async with db.tx() as c:
        reminded = await offers.remind_unopened(c)
        refunded = await money.refund_unopened(c)
        returned = await offers.return_unopened(c, int(await setting("refund_days", c)))
        return {"reminded": reminded, "refunded": refunded, "returned": returned}


@handler("rematch")
async def rematch(payload: dict):
    rows = await db.all("select id from listings where published")
    for r in rows:
        await jobs.enqueue("match_listing", {"listing_id": r["id"]}, dedupe_key=f"match_listing:{r['id']}")
    return {"listings": len(rows)}


async def tick(last: dict[str, float] | None = None) -> None:
    """Queue each scheduled job that is due. "Due" is read from the jobs table itself, so it works the same in a
    long-running worker and in short serverless calls (Vercel), and several workers never double up."""
    for kind, every in SCHEDULE:
        due = await db.val("""select coalesce(max(created_at) < now() - make_interval(secs => %s), true)
                              from jobs where kind = %s and dedupe_key = %s""", (every, kind, f"schedule:{kind}"))
        if due:
            await jobs.enqueue(kind, {}, dedupe_key=f"schedule:{kind}")


async def run_for(seconds: float) -> dict:
    """Serverless mode: queue what's due, then run ready jobs until the time is up (Vercel has no always-on worker).
    Called by /v1/jobs/tick (the open app pings it) and the daily Vercel cron."""
    t0 = time.monotonic()
    await tick()
    n = 0
    while time.monotonic() - t0 < seconds and await jobs.run_one():
        n += 1
    left = await db.val("select count(*) from jobs where status = 'queued' and run_at <= now()")
    return {"ran": n, "waiting": left}


async def loop(stop: asyncio.Event, idle_s: float = 2.0) -> None:
    await db.open_pool()
    last: dict[str, float] = {}
    log.info("worker started")
    while not stop.is_set():
        try:
            await tick(last)
            if not await jobs.run_one():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=idle_s)
                except asyncio.TimeoutError:
                    pass
        except Exception as e:  # e.g. the database restarting: wait and carry on
            log.warning("worker loop: %s", e)
            await asyncio.sleep(5)
    log.info("worker stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stop = asyncio.Event()

    async def run():
        loop_ = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop_.add_signal_handler(sig, stop.set)
        try:
            await loop(stop)
        finally:
            await db.close_pool()

    asyncio.run(run())


if __name__ == "__main__":
    main()
