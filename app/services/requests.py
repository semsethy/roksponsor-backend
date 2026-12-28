"""The request loop: send → opened → talking → agreed → done (or not a fit / withdrawn), plus drafts and invites.

Every status move goes through `transition()`. It decides who is acting (organizer, sponsor or the system), checks
the move against TRANSITIONS, applies its side effects, records history and activity, and tells the other side.
The web app, the worker and the AI agents all use it, so the rules are the same everywhere. The other side is told
in the app and by email (services/mail.py), with the Telegram username and email of whoever acted.
"""
from __future__ import annotations

import time
from datetime import date

from psycopg import AsyncConnection

from .. import db, jobs, rules
from ..auth import Me
from . import mail, money
from .common import activity, fail, need, notify, setting

# from → to → who may make the move. Mirrors TRANSITIONS in public/js/config.js.
TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "sent": {"opened": {"system", "sponsor"}, "talking": {"sponsor"}, "not_a_fit": {"sponsor"}, "withdrawn": {"organizer"}},
    "opened": {"talking": {"sponsor"}, "not_a_fit": {"sponsor"}, "withdrawn": {"organizer"}},
    "talking": {"agreed": {"organizer", "sponsor"}, "not_a_fit": {"sponsor"}, "withdrawn": {"organizer"}, "cancelled": {"organizer", "sponsor"}},
    "agreed": {"talking": {"organizer", "sponsor"}, "done": {"organizer"}, "cancelled": {"organizer", "sponsor"}},
    "not_a_fit": {"opened": {"sponsor"}},   # "Undo", for REOPEN_DAYS (see reopen(), which checks the rest)
}
REOPEN_DAYS = 7
MAX_TIERS = rules.MAX_TIERS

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


async def org_contact(org_id: str, c: AsyncConnection | None = None) -> dict:
    """Name, person, Telegram and email of an org, for the emails the other side gets."""
    r = await db.one("""select o.name, coalesce(o.contact_public->>'name', '') as person, coalesce(o.contact_public->>'role', '') as role, k.telegram, k.email
                        from orgs o left join org_contacts k on k.org_id = o.id where o.id = %s""", (org_id,), c)
    return r or {"name": "", "person": "", "role": "", "telegram": None, "email": None}


async def event_row(c: AsyncConnection, event_id: str) -> dict:
    """The event block emails show: name, the day and the place, and its picture."""
    import datetime as _dt
    e = await db.one("select name, start_date, end_date, venue, city, cover from events where id = %s", (event_id,), c) or {}
    d = e.get("start_date")
    when = (d if isinstance(d, _dt.date) else _dt.date.fromisoformat(str(d)[:10])).strftime("%A %d %B %Y").replace(" 0", " ") if d else "Date not fixed yet"
    return {"name": e.get("name") or "", "line": " · ".join(x for x in [when, ", ".join(y for y in [e.get("venue"), e.get("city")] if y)] if x), "pic": e.get("cover") or ""}


async def other_sponsors(c: AsyncConnection, event_id: str, not_org: str, n: int = 2) -> list[tuple[str, str]]:
    """Up to n published sponsors not asked yet for this event, for "choose who to ask next"."""
    rows = await db.all("""select o.name, l.gives, l.requirements from listings l join orgs o on o.id = l.org_id
                           where l.published and l.org_id <> %s and not exists (select 1 from requests r where r.event_id = %s and r.sponsor_org_id = l.org_id)
                           order by l.published_at desc nulls last limit %s""", (not_org, event_id, n), c)
    out = []
    for x in rows:
        gives = [g.get("label", "") for g in (x["gives"] or [])][:3]
        cap = next((q["rule"]["value"] for q in (x["requirements"] or []) if (q.get("rule") or {}).get("kind") == "maxTotal"), None) \
            or max([float(g.get("max") or 0) for g in (x["gives"] or []) if g.get("category") == "cash"] or [0]) or None
        out.append((x["name"], ", ".join(gives) + (f", up to ${float(cap):,.0f}" if cap else "")))
    return out


async def save_telegram(c: AsyncConnection, me: Me, raw) -> str:
    """Check a Telegram username and keep it on the profile and the org's contacts. Returns the clean username."""
    tg = mail.clean_telegram(raw)
    problem = mail.telegram_problem(tg)
    if problem:
        fail(problem)
    await db.run("update profiles set telegram_username = %s where id = %s", (tg, me.user_id), c)
    await db.run("insert into org_contacts (org_id, telegram) values (%s, %s) on conflict (org_id) do update set telegram = excluded.telegram",
                 (me.org_id, tg), c)
    return tg


async def known_telegram(c: AsyncConnection, org_id: str) -> str | None:
    return await db.val("select telegram from org_contacts where org_id = %s and coalesce(telegram, '') <> ''", (org_id,), c)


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
        pk = next((p for p in (await db.val("select tiers from events where id = %s for update", (r["event_id"],), c) or []) if p.get("id") == t.get("id")), None)
        if pk and pk.get("places"):
            n = await db.val("""select count(*) from requests where event_id = %s and id <> %s and status = 'agreed' and agreed->>'tierId' = %s""",
                             (r["event_id"], request_id, t.get("id")), c)
            if n >= int(pk["places"]):
                fail(f"The {pk['name']} package is full: all {pk['places']} {'place is' if pk['places'] == 1 else 'places are'} taken. Choose another package.", 409)
        if tiers and not t.get("main"):
            tiers = [{**x, "main": x.get("id") == t.get("id")} for x in tiers]
            await db.run("update requests set tiers = %s, items = %s, returns = %s where id = %s",
                         (db.J(tiers), db.J(t.get("items") or []), db.J(t.get("returns") or []), request_id), c)
        await db.run("update requests set agreed = %s where id = %s",
                     (db.J({"tierId": t.get("id"), "tierName": t.get("name"), "total": total, "by": side, "at": now_ms()}), request_id), c)
        if len(r["tiers"] or []) > 1:
            note = note or f"Tier: {t.get('name')}"
    elif to == "opened" and old == "not_a_fit":
        await db.run("update requests set decline = null where id = %s", (request_id,), c)
        note = note or "Undo: open again"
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
        "opened": (f"{me_name} opened your request for {ev_name} again. They're taking another look." if old == "not_a_fit"
                   else f"{me_name} opened your request for {ev_name}."),
        "talking": (f"{me_name} undid “We've agreed” for {ev_name}. You're back to talking." if old == "agreed"
                    else f"{me_name} is interested in your request for {ev_name}."),
        "agreed": f"{me_name} marked “We've agreed” for {ev_name}. Check the terms, or undo if that's wrong.",
        "done": f"{me_name} sent the report for {ev_name}. It's done.",
        "not_a_fit": f"{me_name} said your request for {ev_name} isn't a fit this time.",
        "withdrawn": f"{me_name} withdrew their request for {ev_name}.",
    }.get(to)
    if msg:
        to_org, href = (r["sponsor_org_id"], f"#/inbox/{request_id}") if side == "organizer" else (r["org_id"], f"#/requests/{request_id}")
        email = None
        if (to != "opened" or old == "not_a_fit") and side in ("organizer", "sponsor"):   # "opened" stays in the app: it's not news worth an email
            who = await org_contact(actor_org, c)
            first = (who["person"] or who["name"]).split(" ")[0] or who["name"]
            extra = {"talking": "Message them on Telegram or reply to this email to agree the details." if old != "agreed" else "",
                     "agreed": "Open it to check the terms. Either of you can undo it.",
                     "opened": "They took back their “not a fit”. You don't need to do anything: we email you when they answer.",
                     "not_a_fit": "Their reason is on the request. We show you sponsors that fit better.",
                     "withdrawn": "Nothing more to do. It's gone from your requests.",
                     "done": "Open it to confirm the report."}.get(to, "")
            note_txt = (patch.get("first_message") if to == "talking" and old != "agreed" else note if to in ("not_a_fit", "withdrawn") else None) or None
            person = (who["person"] or who["name"], who["role"] and f"{who['role']}, {who['name']}" or who["name"])
            to_org_side = "organizer" if side == "sponsor" else "sponsor"
            why = (f"You get this because you sent this request. Reply to this email and it goes to {first}." if to_org_side == "organizer"
                   else f"You get this because your listing is open for requests. Reply to this email and it goes to {first}.")
            ev_row = await event_row(c, r["event_id"])
            if to == "talking" and old != "agreed":          # design: Mail-interested
                email = mail.build(f"{me_name} is interested in {ev_name}", [f"{me_name} would like to support your event. Next they say yes to your offer, or change something."],
                                   ("See the offer and their contacts", mail.app_link(href)), mail.contact_html(first, who["telegram"], who["email"]), note_txt, event=ev_row, why=why,
                                   after=f"Nothing is promised yet, and you don't need to do anything. We email you when {me_name} answers.",
                                   pre="You can see each other's contacts now. Their answer to your offer comes next.")
            elif to == "not_a_fit":                          # design: Mail-notfit
                left = int((await db.val("select fc from wallets where org_id = %s", (r["org_id"],), c) or 0) // 10)
                email = mail.build(f"{me_name} can't this time", [f"About {ev_name}."], ("Choose who to ask next", mail.app_link(f"#/find?event={r['event_id']}")),
                                   "", note_txt, why=why, person=person, picks=("Sponsors you haven't asked yet", await other_sponsors(c, r["event_id"], r["sponsor_org_id"])),
                                   after=f"They read this one, so it stays used. You have {left} {'request' if left == 1 else 'requests'} left.", pre=note_txt or f"About {ev_name}.")
            elif to == "withdrawn":                          # design: Mail-withdrawn
                email = mail.build(f"{ev_name}: request withdrawn", [f"{me_name} withdrew their request for {ev_name}."], ("See your other requests", mail.app_link("#/inbox")),
                                   "", note_txt, why=why, person=person, after="You don't need to do anything.", pre="You don't need to do anything.")
            else:
                email = mail.build(msg, [msg, extra], ("Open the request", mail.app_link(href)),
                                   mail.contact_html(first, who["telegram"], who["email"]) if to in ("talking", "agreed") else "", note_txt, why=why, event=ev_row)
            email["replyTo"] = who["email"]
        await notify(to_org, msg, href, c, email=email)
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
        if not await db.val("select 1 from events where id = %s and org_id = %s and deleted_at is null for share", (event_id, me.org_id), c):
            fail("You can only send requests for your own events.")
        sponsor = await db.val("select org_id from listings where id = %s and published", (listing_id,), c)
        if not sponsor:
            fail("This sponsor isn't taking requests right now.")
        if await db.val("select 1 from requests where event_id = %s and listing_id = %s and status <> 'withdrawn'", (event_id, listing_id), c):
            fail("You already sent this sponsor a request for this event.")
        tiers = [t for t in (d.get("tiers") or []) if t.get("items")]
        if not tiers:
            fail("Ask for at least one thing in your tier.")
        if len(tiers) > MAX_TIERS:
            fail(f"A request has at most {MAX_TIERS} packages.")
        main = next((t for t in tiers if t.get("main")), tiers[0])
        tiers = [{**t, "main": t.get("id") == main.get("id")} for t in tiers]
        raw_tg = d.get("telegram") or await known_telegram(c, me.org_id)
        if not mail.clean_telegram(raw_tg):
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
        tg = await save_telegram(c, me, raw_tg)
        await db.run("insert into request_contacts (request_id, telegram, phone) values (%s, %s, %s)", (rid, tg, phone), c)
        if phone:
            await db.run("update profiles set phone = %s where id = %s", (phone, me.user_id), c)
        names = await db.one("select (select name from orgs where id = %s) as sponsor, (select name from events where id = %s) as event, (select name from orgs where id = %s) as me",
                             (sponsor, event_id, me.org_id), c)
        await money.add_credits(c, me.org_id, -cost, f"Sent to {names['sponsor']}: {names['event']}", request_id=rid)
        await db.run("insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source) values (%s, null, 'sent', 'organizer', %s, 'web')",
                     (rid, me.user_id), c)
        ev = await db.one("select name, start_date, end_date, venue, city, guests, cover from events where id = %s", (event_id,), c)
        who = await org_contact(me.org_id, c)
        total_ask = sum(float(i.get("value") or 0) for i in main.get("items") or [])
        when = date.fromisoformat(str(ev["start_date"])[:10]).strftime("%d %b %Y").lstrip("0") if ev.get("start_date") else "Date not fixed yet"
        facts = " · ".join(x for x in [when, ev.get("venue") or ev.get("city"), f"{ev['guests']:,} guests" if ev.get("guests") else None,
                                       f"Asks for about ${total_ask:,.0f}" if total_ask else None] if x)
        first = (who["person"] or who["name"]).split(" ")[0] or who["name"]
        email = mail.build(f"{names['me']} asks {names['sponsor']} to sponsor {names['event']}",
                           [f"New request from {names['me']} for {names['event']}.",
                            "Open it to see the full ask, the proposal and how well it fits your rules."],
                           ("Open the request", mail.app_link(f"#/inbox/{rid}")), mail.contact_html(first, tg, who["email"]),
                           str(d.get("note") or "").strip()[:600] or None, event={"name": names["event"], "line": facts, "pic": ev.get("cover") or ""},
                           why="You get this because your listing is open for requests. Reply to this email and it goes to " + first + ".")
        email["replyTo"] = who["email"]
        await notify(sponsor, f"New request: {names['event']} from {names['me']}.", f"#/inbox/{rid}", c, email=email)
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
    """"I'm interested": the request moves to talking, the organizer gets an email with the sponsor's Telegram and
    email, and the sponsor gets a t.me link to message the organizer straight away."""
    need(me, "sponsor")
    first_message = str(first_message or "")[:2000]
    await move(me, request_id, "talking", note="Sponsor is interested", patch={"talk_mode": "link", "first_message": first_message})
    r = await db.one("""select coalesce(nullif(c.telegram, ''), k.telegram) as telegram from requests r
                        left join request_contacts c on c.request_id = r.id left join org_contacts k on k.org_id = r.org_id
                        where r.id = %s""", (request_id,))
    username = mail.clean_telegram((r or {}).get("telegram"))
    return {"mode": "link", "url": f"https://t.me/{username}" if username else None}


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


async def reopen(me: Me, request_id: str) -> dict:
    """The sponsor takes back "Not a fit": the request is open again and the organizer is told. Only for a few days, only
    before the event starts, and only if they said no before talking (stopping a talk is final)."""
    need(me, "sponsor")
    async with db.tx() as c:
        r = await db.one("""select r.org_id, r.sponsor_org_id, r.status::text as status, e.deleted_at, e.start_date,
                                   (e.start_date is not null and e.start_date <= current_date) as started,
                                   exists (select 1 from request_status_history h where h.request_id = r.id and h.to_status = 'talking') as talked,
                                   coalesce((select max(h.at) from request_status_history h where h.request_id = r.id and h.to_status = 'not_a_fit'), r.updated_at)
                                     < now() - make_interval(days => %s) as late
                            from requests r join events e on e.id = r.event_id where r.id = %s for update of r for share of e""", (REOPEN_DAYS, request_id), c)
        if not r or r["sponsor_org_id"] != me.org_id:
            fail("That request isn't yours.", 404)
        if r["status"] != "not_a_fit":
            fail("There's no “not a fit” to undo on this request.")
        if r["deleted_at"]:
            fail("The organizer removed this event, so it can't be opened again.")
        if r["started"]:
            fail("This event has already started, so it can't be opened again.")
        if r["talked"]:
            fail("You stopped talking about this one, so it can't be opened again. The organizer can ask you for their next event.")
        if r["late"]:
            fail(f"You can undo “Not a fit” for {REOPEN_DAYS} days. That time has passed.")
        await transition(c, request_id, "opened", side="sponsor", user_id=me.user_id)
    return await get_request(me, request_id)


async def withdraw(me: Me, request_id: str) -> dict:
    """Not opened yet: you get it back (credits refunded). Opened: it stays used."""
    need(me, "organizer")
    async with db.tx() as c:
        r = await db.one("select org_id, sponsor_org_id, status::text as status, paid_fc, refunded from requests where id = %s for update", (request_id,), c)
        if not r:
            fail("Request not found", 404)
        side = side_of(me, r)
        if r["status"] == "sent" and r["paid_fc"] and not r["refunded"]:
            await money.add_credits(c, r["org_id"], r["paid_fc"], "Refund: withdrawn before it was opened", request_id=request_id)
            await db.run("update requests set refunded = true where id = %s", (request_id,), c)
        await transition(c, request_id, "withdrawn", side=side, user_id=me.user_id)
    return await get_request(me, request_id)


# ---------- drafts ----------
async def get_draft(me: Me, event_id: str, listing_id: str) -> dict | None:
    need(me, "organizer")
    return await db.one("select draft, updated_at from request_drafts where org_id = %s and event_id = %s and listing_id = %s", (me.org_id, event_id, listing_id))


async def save_draft(me: Me, event_id: str, listing_id: str, draft: dict) -> dict:
    need(me, "organizer")
    if not await db.val("select 1 from events where id = %s and org_id = %s and deleted_at is null", (event_id, me.org_id)):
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
        ev = await db.one("select id, org_id, name from events where id = %s and listed and deleted_at is null", (event_id,), c)
        lid = await db.val("select id from listings where org_id = %s and published", (me.org_id,), c)
        if not ev or not lid:
            fail("Publish your listing first.")
        n = await db.val("insert into invites (event_id, sponsor_org_id) values (%s, %s) on conflict do nothing returning id", (event_id, me.org_id), c)
        if n:
            who = await org_contact(me.org_id, c)
            text = f"{who['name']} invited you to send a request for {ev['name']}."
            first = (who["person"] or who["name"]).split(" ")[0] or who["name"]
            email = mail.build(f"{who['name']} wants to sponsor {ev['name']}", [text, "Open their listing to send them a request when you're ready."],
                               ("See their invitation", mail.app_link(f"#/invite/{n}")), mail.contact_html(first, who["telegram"], who["email"]))
            email["replyTo"] = who["email"]
            await notify(ev["org_id"], text, f"#/listing/{lid}?event={event_id}", c, email=email)
            await activity("invite_sent", org_id=me.org_id, user_id=me.user_id, ref_id=event_id, c=c)


async def uninvite(me: Me, event_id: str) -> None:
    """Take an invitation back, while the organizer hasn't sent a request for it."""
    need(me, "sponsor")
    await db.run("""delete from invites i where i.event_id = %s and i.sponsor_org_id = %s
                    and not exists (select 1 from requests r join listings l on l.id = r.listing_id where r.event_id = i.event_id and l.org_id = i.sponsor_org_id)""",
                 (event_id, me.org_id))


async def my_invites(me: Me) -> list[dict]:
    return await db.all("""select i.id, i.event_id, i.sponsor_org_id, i.at, i.declined_at from invites i
                           where (i.sponsor_org_id = %(v)s or exists (select 1 from events e where e.id = i.event_id and e.org_id = %(v)s))
                             and (i.declined_at is null or i.declined_at > now() - interval '1 day')""", {"v": me.org_id})


async def answer_invite(me: Me, invite_id: str, no: bool) -> None:
    """The organizer says "Not this time" to a sponsor's invitation (or takes it back). The sponsor is told."""
    need(me, "organizer")
    async with db.tx() as c:
        inv = await db.one("""select i.id, i.sponsor_org_id, e.name as event from invites i join events e on e.id = i.event_id
                              where i.id = %s and e.org_id = %s""", (invite_id, me.org_id), c)
        if not inv:
            fail("That invitation isn't there any more.", 404)
        await db.run("update invites set declined_at = " + ("now()" if no else "null") + " where id = %s", (invite_id,), c)
        if no:
            who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
            await notify(inv["sponsor_org_id"], f"{who} said not this time to your invitation for {inv['event']}", "#/find-events", c)
