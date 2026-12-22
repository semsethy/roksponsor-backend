"""The request loop: send → opened → talking → agreed → done (or not a fit / withdrawn), plus drafts and invites.

Every status move goes through `transition()`. It decides who is acting (organizer, sponsor or the system), checks
the move against TRANSITIONS, applies its side effects, records history and activity, and tells the other side.
The web app, the Telegram bot, the worker and the AI agents all use it, so the rules are the same everywhere.
"""
from __future__ import annotations

import re
import time

from psycopg import AsyncConnection

from .. import db, jobs
from ..auth import Me
from . import money
from .common import activity, fail, need, notify, setting

# from → to → who may make the move. Mirrors TRANSITIONS in public/js/config.js.
TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "sent": {"opened": {"system", "sponsor"}, "talking": {"sponsor"}, "not_a_fit": {"sponsor"}, "withdrawn": {"organizer"}},
    "opened": {"talking": {"sponsor"}, "not_a_fit": {"sponsor"}, "withdrawn": {"organizer"}},
    "talking": {"agreed": {"organizer", "sponsor"}, "not_a_fit": {"sponsor"}, "withdrawn": {"organizer"}},
    "agreed": {"talking": {"organizer", "sponsor"}, "done": {"organizer"}},
}

# how a request looks to the viewer's org (%(v)s). The organizer never sees the sponsor's AI screening, and the
# sponsor sees the organizer's contact only once they're talking.
REQ = """((to_jsonb(r) - 'talk_thread_id' - (case when r.org_id = %(v)s then 'screening' else '' end)) || jsonb_build_object(
  'event', to_jsonb(e), 'listing', to_jsonb(l),
  'organizer', org_view(r.org_id, %(v)s), 'sponsor', org_view(r.sponsor_org_id, %(v)s),
  'history', coalesce((select jsonb_agg(to_jsonb(h) order by h.at, h.id) from request_status_history h where h.request_id = r.id), '[]'),
  'contact', case when r.org_id = %(v)s or r.status in ('talking', 'agreed', 'done')
                  then (select to_jsonb(c) - 'request_id' from request_contacts c where c.request_id = r.id) end))"""
FROM = "from requests r join events e on e.id = r.event_id join listings l on l.id = r.listing_id"


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------- reading ----------
async def my_requests(me: Me) -> list[dict]:
    col = "sponsor_org_id" if me.is_sponsor else "org_id"
    return [r["row"] for r in await db.all(f"select {REQ} as row {FROM} where r.{col} = %(v)s order by r.updated_at desc", {"v": me.org_id})]


async def get_request(me: Me, request_id: str) -> dict | None:
    r = await db.one(f"select {REQ} as row {FROM} where r.id = %(id)s and (r.org_id = %(v)s or r.sponsor_org_id = %(v)s)",
                     {"id": request_id, "v": me.org_id})
    return r["row"] if r else None


async def find_for(me: Me, event_id: str, listing_id: str) -> dict | None:
    need(me, "organizer")
    return await db.one("""select id, status::text as status, event_id, listing_id from requests
                           where event_id = %s and listing_id = %s and org_id = %s and status <> 'withdrawn'""", (event_id, listing_id, me.org_id))


# ---------- the one status function ----------
async def transition(c: AsyncConnection, request_id: str, to: str, *, side: str, source: str = "web", note: str | None = None,
                     patch: dict | None = None, user_id: str | None = None) -> dict:
    patch = patch or {}
    r = await db.one("select *, status::text as status from requests where id = %s for update", (request_id,), c)
    if not r:
        fail("Request not found", 404)
    old = r["status"]
    if side not in (TRANSITIONS.get(old, {}).get(to) or set()):
        fail(f"This request can't go from {old} to {to}.")
    ev_name = await db.val("select name from events where id = %s", (r["event_id"],), c)
    actor_org = r["sponsor_org_id"] if side == "sponsor" else r["org_id"]
    me_name = await db.val("select name from orgs where id = %s", (actor_org,), c)

    if to == "agreed":
        tiers = r["tiers"] or []
        t = next((x for x in tiers if x.get("id") == patch.get("tierId")), None) or next((x for x in tiers if x.get("main")), None) \
            or {"id": "t-main", "name": "Your ask", "items": r["items"], "returns": r["returns"]}
        total = sum(float(i.get("value") or 0) for i in (t.get("items") or []))
        if tiers and not t.get("main"):
            tiers = [{**x, "main": x.get("id") == t.get("id")} for x in tiers]
            await db.run("update requests set tiers = %s, items = %s, returns = %s where id = %s",
                         (db.J(tiers), db.J(t.get("items") or []), db.J(t.get("returns") or []), request_id), c)
        await db.run("update requests set agreed = %s where id = %s",
                     (db.J({"tierId": t.get("id"), "tierName": t.get("name"), "total": total, "by": side, "at": now_ms()}), request_id), c)
        if len(r["tiers"] or []) > 1:
            note = note or f"Tier: {t.get('name')}"
    elif to == "talking" and old == "agreed":
        await db.run("update requests set agreed = null where id = %s", (request_id,), c)
        note = note or "Undo: not agreed yet"
    elif to == "talking":
        await db.run("update requests set talk_mode = coalesce(%s, talk_mode), first_message = coalesce(%s, first_message) where id = %s",
                     (patch.get("talk_mode"), patch.get("first_message"), request_id), c)
    elif to == "done":
        report = patch.get("report") or {}
        if not str(report.get("summary") or "").strip():
            fail("Add a short summary before you send.")
        await db.run("update requests set report = %s where id = %s", (db.J({**report, "sentAt": now_ms()}), request_id), c)
        await db.run("update orgs set delivered = delivered + 1 where id = %s", (r["org_id"],), c)
    elif to == "not_a_fit":
        await db.run("update requests set decline = %s where id = %s", (db.J({"text": str(note or "").strip(), "at": now_ms()}), request_id), c)

    await db.run("update requests set status = %s, updated_at = now() where id = %s", (to, request_id), c)
    await db.run("""insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source, note)
                    values (%s, %s, %s, %s, %s, %s, %s)""",
                 (request_id, old, to, side, user_id, source, None if to == "not_a_fit" else note), c)
    await activity("status_changed", org_id=actor_org, user_id=user_id, ref_id=request_id, data={"from": old, "to": to, "side": side, "source": source}, c=c)

    msg = {
        "opened": f"{me_name} opened your request for {ev_name}.",
        "talking": (f"{me_name} undid “We've agreed” for {ev_name}. You're back to talking." if old == "agreed"
                    else f"{me_name} messaged you on Telegram about {ev_name}."),
        "agreed": f"{me_name} marked “We've agreed” for {ev_name}. Check the terms, or undo if that's wrong.",
        "done": f"{me_name} sent the report for {ev_name}. It's done.",
        "not_a_fit": f"{me_name} said your request for {ev_name} isn't a fit this time.",
        "withdrawn": f"{me_name} withdrew their request for {ev_name}.",
    }.get(to)
    if msg:
        if side == "organizer":
            await notify(r["sponsor_org_id"], msg, f"#/inbox/{request_id}", c)
        else:
            await notify(r["org_id"], msg, f"#/requests/{request_id}", c)
    return await db.one("select *, status::text as status from requests where id = %s", (request_id,), c)


def side_of(me: Me, r: dict) -> str:
    if r["org_id"] == me.org_id:
        return "organizer"
    if r["sponsor_org_id"] == me.org_id:
        return "sponsor"
    fail("That request isn't yours.", 404)


async def move(me: Me, request_id: str, to: str, *, note: str | None = None, patch: dict | None = None, as_system: bool = False) -> dict:
    async with db.tx() as c:
        r = await db.one("select org_id, sponsor_org_id from requests where id = %s", (request_id,), c)
        if not r:
            fail("Request not found", 404)
        side = side_of(me, r)
        await transition(c, request_id, to, side="system" if as_system else side, note=note, patch=patch, user_id=me.user_id)
    return await get_request(me, request_id)


# ---------- the moves ----------
async def send(me: Me, event_id: str, listing_id: str) -> dict:
    need(me, "organizer")
    async with db.tx() as c:
        await money.refund_unopened(c, me.org_id)
        draft_row = await db.one("select draft from request_drafts where org_id = %s and event_id = %s and listing_id = %s", (me.org_id, event_id, listing_id), c)
        if not draft_row:
            fail("This request has no details yet. Go back to step 1.")
        d = draft_row["draft"] or {}
        if not await db.val("select 1 from events where id = %s and org_id = %s", (event_id, me.org_id), c):
            fail("You can only send requests for your own events.")
        sponsor = await db.val("select org_id from listings where id = %s and published", (listing_id,), c)
        if not sponsor:
            fail("This sponsor isn't taking requests right now.")
        if await db.val("select 1 from requests where event_id = %s and listing_id = %s and status <> 'withdrawn'", (event_id, listing_id), c):
            fail("You already sent this sponsor a request for this event.")
        tiers = [t for t in (d.get("tiers") or []) if t.get("items")]
        if not tiers:
            fail("Ask for at least one thing in your tier.")
        if len(tiers) > 3:
            fail("A request has at most 3 tiers.")
        main = next((t for t in tiers if t.get("main")), tiers[0])
        tiers = [{**t, "main": t.get("id") == main.get("id")} for t in tiers]
        tg = re.sub(r"^@", "", str(d.get("telegram") or "")).strip() or None
        prof = await db.one("select telegram_linked, telegram_username from profiles where id = %s", (me.user_id,), c)
        if not tg and not prof["telegram_linked"]:
            fail("Add your Telegram username so the sponsor can reach you.")
        cost = int(await setting("per_request_fc", c))
        bal = await db.val("select fc from wallets where org_id = %s for update", (me.org_id,), c) or 0
        if bal < cost:
            fail(f"Sending costs {cost} FC and you have {bal}. Top up in Credits; your request is saved.")
        rid = await db.val(
            """insert into requests (event_id, listing_id, org_id, sponsor_org_id, tiers, items, returns, answers, currency, note, files, paid_fc, rules_snapshot)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, (select requirements from listings where id = %s)) returning id""",
            (event_id, listing_id, me.org_id, sponsor, db.J(tiers), db.J(main.get("items") or []), db.J(main.get("returns") or []),
             db.J(d.get("answers") or {}), "KHR" if d.get("currency") == "KHR" else "USD", str(d.get("note") or "")[:3000],
             db.J(d.get("files") or []), cost, listing_id), c)
        phone = str(d.get("phone") or "").strip() or None
        await db.run("insert into request_contacts (request_id, telegram, phone) values (%s, %s, %s)", (rid, tg or prof["telegram_username"], phone), c)
        if tg:
            await db.run("update profiles set telegram_username = %s where id = %s", (tg, me.user_id), c)
            await db.run("insert into org_contacts (org_id, telegram) values (%s, %s) on conflict (org_id) do update set telegram = excluded.telegram", (me.org_id, tg), c)
        if phone:
            await db.run("update profiles set phone = %s where id = %s", (phone, me.user_id), c)
        names = await db.one("select (select name from orgs where id = %s) as sponsor, (select name from events where id = %s) as event, (select name from orgs where id = %s) as me",
                             (sponsor, event_id, me.org_id), c)
        await money.add_credits(c, me.org_id, -cost, f"Sent to {names['sponsor']}: {names['event']}", request_id=rid)
        await db.run("insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source) values (%s, null, 'sent', 'organizer', %s, 'web')",
                     (rid, me.user_id), c)
        await notify(sponsor, f"New request: {names['event']} from {names['me']}.", f"#/inbox/{rid}", c)
        await db.run("delete from request_drafts where org_id = %s and event_id = %s and listing_id = %s", (me.org_id, event_id, listing_id), c)
        await db.run("update suggestions set status = 'acted', updated_at = now() where event_id = %s and listing_id = %s", (event_id, listing_id), c)
        total = sum(float(i.get("value") or 0) for i in main.get("items") or [])
        await activity("request_sent", org_id=me.org_id, user_id=me.user_id, ref_id=rid,
                       data={"event_id": event_id, "listing_id": listing_id, "tiers": len(tiers), "total": total}, c=c)
        # the sponsor's AI reads and scores it before they open it (app/agents/screening.py)
        await jobs.enqueue("screen_request", {"request_id": rid}, dedupe_key=f"screen:{rid}", c=c)
    return await get_request(me, rid)


async def mark_opened(me: Me, request_id: str) -> dict:
    need(me, "sponsor")
    r = await db.one("select status::text as status, sponsor_org_id from requests where id = %s", (request_id,))
    if not r or r["sponsor_org_id"] != me.org_id:
        fail("That request isn't yours.", 404)
    if r["status"] == "sent":
        return await move(me, request_id, "opened", as_system=True)   # opening is recorded as automatic
    return await get_request(me, request_id)


async def start_talk(me: Me, request_id: str, first_message: str) -> dict:
    need(me, "sponsor")
    from . import telegram
    org = await db.one("select name, desk_status, desk_chat_id, desk_group_name from orgs where id = %s", (me.org_id,))
    desk = org["desk_status"] == "connected" and org["desk_chat_id"]
    first_message = str(first_message or "")[:2000]
    await move(me, request_id, "talking", note="Bot opened a topic in the staff group" if desk else "Sponsor messaged on Telegram",
               patch={"talk_mode": "desk" if desk else "link", "first_message": first_message})
    return await telegram.open_talk(me, request_id, first_message, org)


async def agree(me: Me, request_id: str, tier_id: str | None) -> dict:
    return await move(me, request_id, "agreed", patch={"tierId": tier_id})


async def undo_agree(me: Me, request_id: str) -> dict:
    return await move(me, request_id, "talking")


async def report(me: Me, request_id: str, report: dict) -> dict:
    need(me, "organizer")
    proofs = [{k: v for k, v in (p or {}).items() if k != "preview"} for p in (report.get("proofs") or [])]
    for p in proofs:
        if p.get("path") and not str(p["path"]).startswith(me.org_id + "/"):
            fail("Photos must be uploaded from your own account.")
    return await move(me, request_id, "done", patch={"report": {**report, "proofs": proofs}})


async def decline(me: Me, request_id: str, text: str) -> dict:
    need(me, "sponsor")
    return await move(me, request_id, "not_a_fit", note=str(text or "").strip()[:2000])


async def withdraw(me: Me, request_id: str) -> dict:
    need(me, "organizer")
    return await move(me, request_id, "withdrawn")


# ---------- drafts ----------
async def get_draft(me: Me, event_id: str, listing_id: str) -> dict | None:
    need(me, "organizer")
    return await db.one("select draft, updated_at from request_drafts where org_id = %s and event_id = %s and listing_id = %s", (me.org_id, event_id, listing_id))


async def save_draft(me: Me, event_id: str, listing_id: str, draft: dict) -> dict:
    need(me, "organizer")
    if not await db.val("select 1 from events where id = %s and org_id = %s", (event_id, me.org_id)):
        fail("You can only make requests for your own events.")
    await db.run("""insert into request_drafts (org_id, event_id, listing_id, draft, updated_at) values (%s, %s, %s, %s, now())
                    on conflict (org_id, event_id, listing_id) do update set draft = excluded.draft, updated_at = now()""",
                 (me.org_id, event_id, listing_id, db.J(draft)))
    return await get_draft(me, event_id, listing_id)


async def my_drafts(me: Me) -> list[dict]:
    need(me, "organizer")
    return await db.all("""select d.draft, d.event_id, d.listing_id, d.updated_at, to_jsonb(e) as event,
                                  to_jsonb(l) || jsonb_build_object('org', org_view(l.org_id, %(v)s)) as listing
                           from request_drafts d join events e on e.id = d.event_id join listings l on l.id = d.listing_id
                           where d.org_id = %(v)s order by d.updated_at desc""", {"v": me.org_id})


async def delete_draft(me: Me, event_id: str, listing_id: str) -> None:
    need(me, "organizer")
    await db.run("delete from request_drafts where org_id = %s and event_id = %s and listing_id = %s", (me.org_id, event_id, listing_id))


# ---------- invites ----------
async def invite(me: Me, event_id: str) -> None:
    need(me, "sponsor")
    async with db.tx() as c:
        ev = await db.one("select id, org_id, name from events where id = %s and listed", (event_id,), c)
        lid = await db.val("select id from listings where org_id = %s and published", (me.org_id,), c)
        if not ev or not lid:
            fail("Publish your listing first.")
        n = await db.run("insert into invites (event_id, sponsor_org_id) values (%s, %s) on conflict do nothing", (event_id, me.org_id), c)
        if n:
            name = await db.val("select name from orgs where id = %s", (me.org_id,), c)
            await notify(ev["org_id"], f"{name} invited you to send a request for {ev['name']}.", f"#/listing/{lid}?event={event_id}", c)
            await activity("invite_sent", org_id=me.org_id, user_id=me.user_id, ref_id=event_id, c=c)


async def my_invites(me: Me) -> list[dict]:
    return await db.all("""select i.id, i.event_id, i.sponsor_org_id, i.at from invites i
                           where i.sponsor_org_id = %(v)s or exists (select 1 from events e where e.id = i.event_id and e.org_id = %(v)s)""", {"v": me.org_id})
