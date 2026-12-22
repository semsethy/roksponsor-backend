"""Inbox screening: every new request is read and scored for the sponsor before they open it.

The job runs the scoring graph (app/graphs/request.py: load → rule checks → AI rating → combine in code) as the
sponsor, and stores the result on the request. The sponsor's inbox and request page show it at once, and opening
the request doesn't wait for the AI. If the listing changes later, the next open scores it again.
"""
from __future__ import annotations

from .. import db
from ..data import DbData
from ..graphs import request as req
from ..jobs import handler


async def screen(request_id: str) -> dict | None:
    r = await db.one("select sponsor_org_id from requests where id = %s", (request_id,))
    if not r:
        return None
    result = await req.score_request(DbData(r["sponsor_org_id"]), request_id)
    await db.run("update requests set screening = %s, screened_at = now() where id = %s", (db.J(result), request_id))
    return result


async def cached(request_id: str) -> dict | None:
    """The stored screening, if the listing hasn't changed since."""
    r = await db.one("""select r.screening from requests r join listings l on l.id = r.listing_id
                        where r.id = %s and r.screening is not null and r.screened_at >= l.updated_at""", (request_id,))
    return r["screening"] if r else None


@handler("screen_request")
async def screen_request(payload: dict):
    out = await screen(payload["request_id"])
    return {"band": out and out.get("band"), "total": out and out.get("total")}
