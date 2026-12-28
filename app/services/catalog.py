"""Events (organizers) and listings (sponsors): who may see and change them.

Saving an event or a published listing queues a matching job, so the other side hears about a good fit without
searching (app/agents/matching.py).
"""
from __future__ import annotations

from datetime import date

from .. import db, jobs, rules
from ..auth import Me
from ..data import open_link
from .common import activity, fail, need
from .requests import known_telegram, save_telegram, transition

# what an event looks like to a viewer: the row, its organizer as the viewer may see them
# how many sponsors have agreed to each package, for packages with a set number of places: {package id: n}
TAKEN = """(select coalesce(jsonb_object_agg(t.k, t.n), '{}'::jsonb) from (select q.agreed->>'tierId' as k, count(*) as n from requests q
            where q.event_id = e.id and q.status = 'agreed' and q.agreed->>'tierId' is not null group by 1) t)"""
EVENT = "to_jsonb(e) || jsonb_build_object('org', org_view(e.org_id, %(v)s), 'taken', " + TAKEN + ")"
LISTING = "to_jsonb(l) || jsonb_build_object('org', org_view(l.org_id, %(v)s))"

EVENT_SEEN = """(((e.listed or e.org_id = %(v)s) and e.deleted_at is null) or exists (select 1 from requests q where q.event_id = e.id and q.sponsor_org_id = %(v)s))"""
LISTING_SEEN = """(l.published or l.org_id = %(v)s or exists (select 1 from requests q where q.listing_id = l.id and q.org_id = %(v)s))"""


# ---------- events ----------
async def my_events(me: Me) -> list[dict]:
    need(me, "organizer")
    return [r["row"] for r in await db.all(
        f"""select {EVENT} || jsonb_build_object('requests',
              coalesce((select jsonb_agg(jsonb_build_object('status', r.status)) from requests r where r.event_id = e.id), '[]')) as row
            from events e where e.org_id = %(v)s and e.deleted_at is null order by e.past, e.start_date nulls last""", {"v": me.org_id})]


async def get_event(me: Me | None, event_id: str) -> dict | None:
    """Someone not signed in sees an open event with its closed parts left out (see visitor_event)."""
    r = await db.one(f"select {EVENT} as row from events e where e.id = %(id)s and {EVENT_SEEN}", {"id": event_id, "v": me.org_id if me else None})
    if not r:
        return None
    return r["row"] if me else visitor_event(r["row"])


async def proposal_link(me: Me, event_id: str) -> dict:
    """The proposal file, for the organizer who owns the event and for sponsors they asked."""
    e = await db.one("""select e.org_id, e.proposal from events e where e.id = %(id)s and (e.org_id = %(v)s or exists
                          (select 1 from requests q where q.event_id = e.id and q.sponsor_org_id = %(v)s and q.status <> 'withdrawn'))""",
                     {"id": event_id, "v": me.org_id})
    if not e:
        fail("Only sponsors who were asked can open this proposal.", 404)
    p = e["proposal"] or {}
    if not p.get("path"):
        fail("This proposal's file isn't on RokSponsor. Ask the organizer to send it to you.", 404)
    return {"url": await open_link(str(e["org_id"]), p["path"]), "name": p.get("name") or "Proposal"}


# ---------- what someone who isn't signed in sees ("Look around first") ----------
# The first 2 of what a sponsor gives and wants back (or an event needs) are open; the rest, every rule and question,
# past events and the proposal open with a free account. `locked` says how many of each there are, for the closed parts.
VISITOR_DROP = ("proposal", "fields", "extra", "photos", "criteria", "tiers", "taken", "package_note")


def _wants_first(wants: list) -> list:
    return sorted(wants or [], key=lambda w: 0 if w.get("starred") else 1)


def visitor_listing(row: dict) -> dict:
    reqs = row.get("requirements") or []
    rules = [q for q in reqs if q.get("type") == "rule" and (q.get("rule") or {}).get("kind") != "wantsMost"]
    asks = [q for q in reqs if q.get("type") != "rule"]
    past = row.get("past") or []
    out = {k: v for k, v in row.items() if k not in VISITOR_DROP}
    gives = row.get("gives") or []
    total = sum(float(g.get("max") or g.get("value") or 0) for g in gives)
    cap = next(((q.get("rule") or {}).get("value") for q in rules if (q.get("rule") or {}).get("kind") == "maxTotal"), None)
    shown = [q for q in rules if (q.get("rule") or {}).get("kind") in ("city", "minGuests")]   # where and how big: on the open page
    out.update(gives=gives[:2], wants=_wants_first(row.get("wants"))[:2],
               requirements=(shown or rules[:1]) + asks[:1], past=[{"name": p.get("name") or p.get("title"), "img": p.get("img")} for p in past[:1]],
               locked={"gives": len(gives), "wants": len(row.get("wants") or []), "rules": len(rules),
                       "asks": len(asks), "past": len(past), "worth": round(min(total, float(cap)) if cap else total),
                       "cash": round(sum(float(g.get("max") or 0) for g in gives if g.get("category") == "cash"))})
    return out


def visitor_event(row: dict) -> dict:
    needs = [n for n in (row.get("needs") or []) if n.get("on") is not False]
    offers = row.get("offers") or []
    out = {k: v for k, v in row.items() if k not in VISITOR_DROP}
    out.update(needs=needs[:2], offers=offers[:1], locked={"needs": len(needs), "offers": len(offers)})
    return out


async def open_events(me: Me | None) -> list[dict]:
    rows = await db.all(f"""select {EVENT} as row from events e
                            where e.deleted_at is null and e.listed and not e.past and (e.start_date is null or e.start_date >= current_date)""", {"v": me.org_id if me else None})
    # not signed in: the cards and fit counts still work; the proposal, answers and photos stay closed
    return [r["row"] if me else {k: v for k, v in r["row"].items() if k not in VISITOR_DROP} for r in rows]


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
    if str(row["cover"] or "").startswith("data:") and not (row["cover"].startswith(("data:image/png;base64,", "data:image/jpeg;base64,")) and len(row["cover"]) <= 400_000):
        fail("That photo can't be used. Choose a smaller JPG or PNG.")
    if "tiers" in ev:   # a page that doesn't know about packages (an old open tab) must not wipe them
        row["tiers"] = db.J(rules.clean_packages(ev["tiers"], ev.get("currency")))
    if "packageNote" in ev:
        row["package_note"] = str(ev.get("packageNote") or "").strip()[:300] or None
    async with db.tx() as c:
        raw_tg = ev.get("telegram") or await known_telegram(c, me.org_id)
        if not raw_tg:
            fail("Add your Telegram username before you save. Sponsors who open your event message you there.")
        await save_telegram(c, me, raw_tg)
        if ev.get("id"):
            sets = ", ".join(f"{k} = %({k})s" for k in row)
            n = await db.run(f"update events set {sets} where id = %(id)s and org_id = %(org)s and deleted_at is null", {**row, "id": ev["id"], "org": me.org_id}, c)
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


ACTIVE = ("sent", "opened", "talking", "agreed")


async def delete_event(me: Me, event_id: str) -> dict:
    """No requests: gone for good. Requests still open or agreed: refused, naming the sponsors. Only finished requests:
    it leaves every list, and the sponsors keep their history of it."""
    need(me, "organizer")
    async with db.tx() as c:
        # locking the event also makes a request being sent for it right now wait (requests.send reads it "for share")
        ev = await db.one("select id, name from events where id = %s and org_id = %s and deleted_at is null for update", (event_id, me.org_id), c)
        if not ev:
            fail("That event isn't there any more, or it isn't yours.", 404)
        rows = await db.all("""select r.id, r.status::text as status, r.returned_at, o.name from requests r join orgs o on o.id = r.sponsor_org_id
                               where r.event_id = %s order by o.name""", (event_id,), c)
        busy = list(dict.fromkeys(r["name"] for r in rows if r["status"] in ACTIVE and not (r["status"] == "sent" and r["returned_at"])))
        if busy:
            fail(f"You still have a request open with {rules.join_and(busy)}. Withdraw or cancel it first, then delete {ev['name']}.", 409)
        await activity("event_deleted", org_id=me.org_id, user_id=me.user_id, ref_id=event_id, data={"kept_requests": len(rows)}, c=c)
        await db.run("delete from embeddings where owner_kind = 'event' and owner_id = %s", (event_id,), c)
        if not rows:
            await db.run("delete from events where id = %s", (event_id,), c)
            return {"deleted": True, "kept": 0}
        for r in rows:            # never opened in 14 days, and already handed back: close it
            if r["status"] == "sent":
                await transition(c, r["id"], "withdrawn", side="organizer", user_id=me.user_id)
        for table in ("request_drafts", "invites", "suggestions"):
            await db.run(f"delete from {table} where event_id = %s", (event_id,), c)
        await db.run("update events set deleted_at = now(), listed = false where id = %s", (event_id,), c)
        return {"deleted": True, "kept": len(rows)}


# ---------- listings ----------
async def published_listings(me: Me | None) -> list[dict]:
    rows = await db.all(f"select {LISTING} as row from listings l where l.published", {"v": me.org_id if me else None})
    # not signed in: the rules stay (the home page counts who fits), the questions, scoring, tiers and past events don't
    if me:
        return [r["row"] for r in rows]
    return [{**{k: v for k, v in r["row"].items() if k not in VISITOR_DROP}, "past": [],
             "requirements": [q for q in (r["row"].get("requirements") or []) if q.get("type") == "rule"]} for r in rows]


async def get_listing(me: Me | None, listing_id: str) -> dict | None:
    """Someone not signed in sees a published listing with its closed parts left out (see visitor_listing)."""
    r = await db.one(f"select {LISTING} as row from listings l where l.id = %(id)s and {LISTING_SEEN}", {"id": listing_id, "v": me.org_id if me else None})
    if not r:
        return None
    return r["row"] if me else visitor_listing(r["row"])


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
