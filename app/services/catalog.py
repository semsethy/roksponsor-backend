"""Events (organizers) and listings (sponsors): who may see and change them.

Saving an event or a published listing queues a matching job, so the other side hears about a good fit without
searching (app/agents/matching.py).
"""
from __future__ import annotations

from datetime import date

from .. import db, jobs
from ..auth import Me
from .common import fail, need
from .requests import known_telegram, save_telegram

# what an event looks like to a viewer: the row, its organizer as the viewer may see them
EVENT = "to_jsonb(e) || jsonb_build_object('org', org_view(e.org_id, %(v)s))"
LISTING = "to_jsonb(l) || jsonb_build_object('org', org_view(l.org_id, %(v)s))"

EVENT_SEEN = """(e.listed or e.org_id = %(v)s or exists (select 1 from requests q where q.event_id = e.id and q.sponsor_org_id = %(v)s))"""
LISTING_SEEN = """(l.published or l.org_id = %(v)s or exists (select 1 from requests q where q.listing_id = l.id and q.org_id = %(v)s))"""


# ---------- events ----------
async def my_events(me: Me) -> list[dict]:
    need(me, "organizer")
    return [r["row"] for r in await db.all(
        f"""select {EVENT} || jsonb_build_object('requests',
              coalesce((select jsonb_agg(jsonb_build_object('status', r.status)) from requests r where r.event_id = e.id), '[]')) as row
            from events e where e.org_id = %(v)s order by e.past, e.start_date nulls last""", {"v": me.org_id})]


async def get_event(me: Me, event_id: str) -> dict | None:
    r = await db.one(f"select {EVENT} as row from events e where e.id = %(id)s and {EVENT_SEEN}", {"id": event_id, "v": me.org_id})
    return r["row"] if r else None


async def open_events(me: Me | None) -> list[dict]:
    rows = await db.all(f"""select {EVENT} as row from events e
                            where e.listed and not e.past and (e.start_date is null or e.start_date >= current_date)""", {"v": me.org_id if me else None})
    return [r["row"] for r in rows]


def _int(v):
    try:
        return None if v in ("", None) else round(float(v))
    except (TypeError, ValueError):
        return None


def _date(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


async def save_event(me: Me, ev: dict) -> dict:
    need(me, "organizer")
    name = str(ev.get("name") or "").strip()
    if not name:
        fail("Add the event name.")
    start, end = _date(ev.get("start")), _date(ev.get("end"))
    kind = ev.get("dateKind")
    if kind not in ("one", "range", "not_fixed"):
        kind = ("range" if end and end != start else "one") if start else "not_fixed"
    if start and end and end < start:
        fail("The end date is before the start date.")
    row = {"name": name[:200], "type": ev.get("type") or None, "description": (ev.get("description") or None) and str(ev["description"])[:5000],
           "city": ev.get("city") or None, "venue": ev.get("venue") or None, "date_kind": kind, "start_date": start, "end_date": end or start,
           "guests": _int(ev.get("guests")), "guests_last": _int(ev.get("guestsLast")), "audience": ev.get("audience") or None,
           "age": ev.get("age") or None, "cover": ev.get("cover") or None, "needs": db.J(ev.get("needs") or []), "offers": db.J(ev.get("offers") or []),
           "proposal": db.J(ev.get("proposal")) if ev.get("proposal") else None, "fields": db.J(ev.get("fields") or {}),
           "extra": db.J(ev.get("extra") or []), "photos": db.J(ev.get("photos") or []), "listed": ev.get("listed") is not False}
    async with db.tx() as c:
        raw_tg = ev.get("telegram") or await known_telegram(c, me.org_id)
        if not raw_tg:
            fail("Add your Telegram username before you save. Sponsors who open your event message you there.")
        await save_telegram(c, me, raw_tg)
        if ev.get("id"):
            sets = ", ".join(f"{k} = %({k})s" for k in row)
            n = await db.run(f"update events set {sets} where id = %(id)s and org_id = %(org)s", {**row, "id": ev["id"], "org": me.org_id}, c)
            if not n:
                fail("That event isn't yours.", 404)
            event_id = ev["id"]
        else:
            cols = ", ".join(row)
            vals = ", ".join(f"%({k})s" for k in row)
            event_id = await db.val(f"insert into events (org_id, {cols}) values (%(org)s, {vals}) returning id", {**row, "org": me.org_id}, c)
        if row["listed"]:
            await jobs.enqueue("match_event", {"event_id": event_id}, dedupe_key=f"match_event:{event_id}", delay_s=20, c=c)
    return await get_event(me, event_id)


# ---------- listings ----------
async def published_listings(me: Me | None) -> list[dict]:
    return [r["row"] for r in await db.all(f"select {LISTING} as row from listings l where l.published", {"v": me.org_id if me else None})]


async def get_listing(me: Me, listing_id: str) -> dict | None:
    r = await db.one(f"select {LISTING} as row from listings l where l.id = %(id)s and {LISTING_SEEN}", {"id": listing_id, "v": me.org_id})
    return r["row"] if r else None


async def my_listing(me: Me) -> dict | None:
    need(me, "sponsor")
    r = await db.one(f"select {LISTING} as row from listings l where l.org_id = %(v)s", {"v": me.org_id})
    return r["row"] if r else None


async def save_listing(me: Me, listing: dict, publish: bool | None) -> dict:
    need(me, "sponsor")
    crit = listing.get("criteria") or []
    if crit and sum(int(float(c.get("weight") or 0)) for c in crit) != 100:
        fail("Scoring weights must add up to 100.")
    if publish:
        if not str(listing.get("title") or "").strip():
            fail("Add a title in About before you publish.")
        if not listing.get("gives"):
            fail("Add at least one thing you give before you publish.")
    row = {"title": str(listing.get("title") or "")[:200], "about": listing.get("about") or None, "objective": listing.get("objective") or None,
           "closes_days": int(listing.get("closes") or 30), "gives": db.J(listing.get("gives") or []), "wants": db.J(listing.get("wants") or []),
           "requirements": db.J(listing.get("requirements") or []), "criteria": db.J(crit), "tiers": db.J(listing.get("tiers") or []),
           "past": db.J(listing.get("past") or [])}
    sets = ", ".join(f"{k} = excluded.{k}" for k in row)
    cols, vals = ", ".join(row), ", ".join(f"%({k})s" for k in row)
    async with db.tx() as c:
        raw_tg = listing.get("telegram") or await known_telegram(c, me.org_id)
        if publish and not raw_tg:
            fail("Add your Telegram username before you publish. Organizers who open your listing message you there.")
        if raw_tg:
            await save_telegram(c, me, raw_tg)
        lid = await db.val(f"insert into listings (org_id, {cols}) values (%(org)s, {vals}) on conflict (org_id) do update set {sets} returning id",
                           {**row, "org": me.org_id}, c)
        if publish is not None:
            await db.run("update listings set published = %s, published_at = case when %s then now() else published_at end where id = %s",
                         (bool(publish), bool(publish), lid), c)
        if await db.val("select published from listings where id = %s", (lid,), c):
            await jobs.enqueue("match_listing", {"listing_id": lid}, dedupe_key=f"match_listing:{lid}", delay_s=20, c=c)
    return await get_listing(me, lid)
