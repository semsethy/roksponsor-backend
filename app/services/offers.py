"""Offers: after the sponsor says "I'm interested", both sides settle the same lines until both say yes.

The design's loop (Organizer and Sponsor pages, "Offers"):
* either side can change the lines (what the sponsor gives, what the organizer gives back) and add a few words:
  that is a new offer, it counts as a yes from whoever sent it, and it is the other side's turn;
* either side can write in what they agreed on Telegram: the same, marked as written in after Telegram;
* "Say yes" on the other side's offer: when both said yes to the same version, the request is agreed;
* either side can stop politely while talking (the sponsor: not a fit; the organizer: withdrawn);
* after the event the organizer sends the report, and the sponsor confirms it.

Outside the app: one reminder to the sponsor after 5 days if the request isn't opened, and after 14 days the organizer
gets the request back (credits refunded if they paid). Each step tells the other side in the app and by email.
"""
from __future__ import annotations

from psycopg import AsyncConnection

from .. import db
from ..auth import Me
from ..config import settings
from . import mail
from .common import activity, fail, notify
from .requests import get_request, now_ms, org_contact, side_of, transition

OTHER = {"organizer": "sponsor", "sponsor": "organizer"}


def _clean_lines(items, kind: str) -> list[dict]:
    if not isinstance(items, list):
        fail(f"The {kind} must be a list.")
    out = []
    for i in items[:30]:
        if not isinstance(i, dict):
            continue
        label = str(i.get("label") or "").strip()[:200]
        if not label:
            continue
        try:
            value = max(0.0, float(i.get("value") or 0))
        except (TypeError, ValueError):
            fail(f"“{label}” needs an amount in dollars.")
        out.append({**{k: v for k, v in i.items() if k in ("id", "giveId", "wantId", "qty", "unit", "detail", "own")}, "label": label, "value": value})
    return out


async def _load(c: AsyncConnection, me: Me, request_id: str) -> tuple[dict, str]:
    r = await db.one("select *, status::text as status from requests where id = %s for update", (request_id,), c)
    if not r:
        fail("Request not found", 404)
    return r, side_of(me, r)


async def _tell(c: AsyncConnection, r: dict, side: str, text: str, lines: list[str], button: str, note: str | None = None) -> None:
    """In the app and by email, to the side that didn't act, with the actor's Telegram and email."""
    actor = r["sponsor_org_id"] if side == "sponsor" else r["org_id"]
    to_org, href = (r["org_id"], f"#/requests/{r['id']}") if side == "sponsor" else (r["sponsor_org_id"], f"#/inbox/{r['id']}")
    who = await org_contact(actor, c)
    first = (who["person"] or who["name"]).split(" ")[0] or who["name"]
    email = mail.build(text, [text, *lines], (button, mail.app_link(href)), mail.contact_html(first, who["telegram"], who["email"]), note)
    email["replyTo"] = who["email"]
    await notify(to_org, text, href, c, email=email)


def _total(items: list[dict]) -> float:
    return round(sum(float(i.get("value") or 0) for i in items), 2)


async def _names(c, r) -> tuple[str, str]:
    ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
    return ev, ""


async def send_offer(me: Me, request_id: str, body: dict, *, source: str = "web") -> dict:
    """A changed offer (source web) or what was agreed on Telegram, written in (source telegram)."""
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if r["status"] != "talking":
            fail("You can change the offer only while you're talking.")
        items = _clean_lines(body.get("items", r["items"] or []), "lines")
        returns = _clean_lines(body.get("returns", r["returns"] or []), "lines you give back")
        if not items:
            fail("Keep at least one thing the sponsor gives.")
        words = str(body.get("words") or "").strip()[:2000]
        old = r["offer"] or {}
        offer = {"v": int(old.get("v") or 0) + 1, "by": side, "at": now_ms(), "words": words, "source": source,
                 "yes": {side: now_ms(), OTHER[side]: None}, "total": _total(items),
                 "before": {"items": r["items"] or [], "returns": r["returns"] or [], "total": _total(r["items"] or [])}}
        tiers = [{"id": "t-main", "name": "Agreed lines", "main": True, "items": items, "returns": returns}]
        await db.run("update requests set items = %s, returns = %s, tiers = %s, offer = %s, updated_at = now() where id = %s",
                     (db.J(items), db.J(returns), db.J(tiers), db.J(offer), request_id), c)
        note = "Wrote in what was agreed on Telegram" if source == "telegram" else "Changed the offer"
        await db.run("""insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source, note)
                        values (%s, 'talking', 'talking', %s, %s, %s, %s)""", (request_id, side, me.user_id, source, note), c)
        await activity("offer_sent", org_id=me.org_id, user_id=me.user_id, ref_id=request_id, data={"v": offer["v"], "source": source, "total": offer["total"]}, c=c)
        who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
        ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
        if source == "telegram":
            text = f"{who} wrote in what you agreed on Telegram for {ev}."
            lines = [f"Check the lines: ${offer['total']:,.0f} in all. If it's right, say yes and it's agreed.", "If something is wrong, change it."]
            button = "Check and say yes"
        else:
            text = f"{who} changed the offer for {ev}."
            lines = [f"The offer is now ${offer['total']:,.0f} (it was ${offer['before']['total']:,.0f}). It's your turn: say yes, or change something.",
                     "Nothing is agreed until you both say yes."]
            button = "Open the offer"
        await _tell(c, {**r, "id": request_id}, side, text, lines, button, words or None)
    return await get_request(me, request_id)


async def say_yes(me: Me, request_id: str) -> dict:
    """Yes to the offer as it stands. When the other side said yes to the same version, it's agreed."""
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if r["status"] != "talking":
            fail("You can say yes only while you're talking.")
        # no changed offer yet: the organizer's request as sent counts as their yes
        offer = r["offer"] or {"v": 0, "by": "organizer", "yes": {"organizer": now_ms(), "sponsor": None}, "total": _total(r["items"] or [])}
        yes = {**(offer.get("yes") or {}), side: now_ms()}
        offer = {**offer, "yes": yes}
        await db.run("update requests set offer = %s, updated_at = now() where id = %s", (db.J(offer), request_id), c)
        if yes.get(OTHER[side]):
            await transition(c, request_id, "agreed", side=side, user_id=me.user_id, patch={"tierId": "t-main"}, note="You both said yes")
            await _agreed_mail(c, r, request_id)
        else:
            await db.run("""insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source, note)
                            values (%s, 'talking', 'talking', %s, %s, 'web', 'Said yes')""", (request_id, side, me.user_id), c)
            who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
            ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
            await _tell(c, {**r, "id": request_id}, side, f"{who} said yes to the offer for {ev}.",
                        ["Say yes too and it's agreed, or change something."], "Open the offer")
    return await get_request(me, request_id)


async def _agreed_mail(c: AsyncConnection, r: dict, request_id: str) -> None:
    """Agreed: the same email for both, with what each promised and by when."""
    ev = await db.one("select name, start_date, end_date from events where id = %s", (r["event_id"],), c)
    rr = await db.one("select items, returns from requests where id = %s", (request_id,), c)
    gives = ", ".join(i["label"] for i in rr["items"] or []) or "what you agreed"
    back = ", ".join(i["label"] for i in rr["returns"] or []) or "a report after the event"
    total = _total(rr["items"] or [])
    lines = [f"Worth ${total:,.0f}. The sponsor gives: {gives}.", f"The organizer gives back: {back}.",
             f"The report opens on the last event day{(' (' + str(ev['end_date'] or ev['start_date']) + ')') if (ev['end_date'] or ev['start_date']) else ''}."]
    for org, href in ((r["org_id"], f"#/requests/{request_id}"), (r["sponsor_org_id"], f"#/inbox/{request_id}")):
        text = f"You both said yes: {ev['name']}"
        await notify(org, text, href, c, email=mail.build(text, [text + ".", *lines], ("Open what you agreed", mail.app_link(href))))


async def stop(me: Me, request_id: str, words: str) -> dict:
    """Stop politely while talking: for the sponsor it's not a fit, for the organizer it's withdrawn."""
    words = str(words or "").strip()[:2000]
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if r["status"] != "talking":
            fail("You can stop only while you're talking.")
        await transition(c, request_id, "not_a_fit" if side == "sponsor" else "withdrawn", side=side, user_id=me.user_id,
                         note=words or "Stopped politely")
    return await get_request(me, request_id)


async def confirm_report(me: Me, request_id: str) -> dict:
    """The sponsor confirms the organizer's report: it then counts on the organizer's track record."""
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if side != "sponsor":
            fail("Only the sponsor confirms the report.")
        if r["status"] != "done" or not r["report"]:
            fail("There is no report to confirm yet.")
        if (r["report"] or {}).get("confirmedAt"):
            return await get_request(me, request_id)
        await db.run("update requests set report = report || %s, updated_at = now() where id = %s",
                     (db.J({"confirmedAt": now_ms()}), request_id), c)
        await db.run("""insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source, note)
                        values (%s, 'done', 'done', 'sponsor', %s, 'web', 'Confirmed the report')""", (request_id, me.user_id), c)
        who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
        ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
        await _tell(c, {**r, "id": request_id}, "sponsor", f"{who} confirmed your report for {ev}.",
                    ["It now shows on your profile as a sponsorship you delivered."], "Open the request")
    return await get_request(me, request_id)


# ---------- outside the app: the worker ----------
async def remind_unopened(c: AsyncConnection) -> int:
    """One reminder to the sponsor, 5 days after a request arrived and still isn't opened."""
    days = int(settings.remind_after_days)
    rows = await db.all("""select r.id, r.org_id, r.sponsor_org_id, e.name as ev, o.name as org, r.created_at
                           from requests r join events e on e.id = r.event_id join orgs o on o.id = r.org_id
                           where r.status = 'sent' and r.reminded_at is null and r.created_at < now() - make_interval(days => %s)
                           for update of r skip locked""", (days,), c)
    for q in rows:
        await db.run("update requests set reminded_at = now() where id = %s", (q["id"],), c)
        text = f"Reminder: {q['org']} asked you to sponsor {q['ev']}"
        lines = [f"{q['org']} sent this request {days} days ago and it isn't opened yet. This is the only reminder.",
                 "If you don't open it within 14 days of when it arrived, it goes back to them."]
        await notify(q["sponsor_org_id"], text, f"#/inbox/{q['id']}", c, email=mail.build(text, lines, ("Open the request", mail.app_link(f"#/inbox/{q['id']}"))))
    return len(rows)


async def return_unopened(c: AsyncConnection, days: int) -> int:
    """After `days` unopened: the organizer gets the request back (in the app and by email), whether or not it was paid."""
    rows = await db.all("""select r.id, r.org_id, r.paid_fc, e.name as ev, o.name as sp from requests r
                           join events e on e.id = r.event_id join orgs o on o.id = r.sponsor_org_id
                           where r.status = 'sent' and r.returned_at is null and r.created_at < now() - make_interval(days => %s)
                           for update of r skip locked""", (days,), c)
    for q in rows:
        await db.run("update requests set returned_at = now() where id = %s", (q["id"],), c)
        text = f"{q['sp']} didn't open your request for {q['ev']}: you have it back"
        lines = [f"{q['sp']} didn't open it in {days} days.",
                 "Your request is back, so you can send it to another sponsor." + (" The credits are back in your account too." if q["paid_fc"] else "")]
        await notify(q["org_id"], text, f"#/requests/{q['id']}", c, email=mail.build(text, lines, ("See who else fits", mail.app_link(f"#/find"))))
    return len(rows)
