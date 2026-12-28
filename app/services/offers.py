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
from .requests import event_row, get_request, now_ms, org_contact, other_sponsors, side_of, transition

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


async def _tell(c: AsyncConnection, r: dict, side: str, text: str, lines: list[str], button: str, note: str | None = None, **more) -> None:
    """In the app and by email, to the side that didn't act: who acted (their name and role), their words, then the
    design's blocks (`more`: tables, picks, after, event). The reply goes to the person who acted."""
    actor = r["sponsor_org_id"] if side == "sponsor" else r["org_id"]
    to_org, href = (r["org_id"], f"#/requests/{r['id']}") if side == "sponsor" else (r["sponsor_org_id"], f"#/inbox/{r['id']}")
    who = await org_contact(actor, c)
    first = (who["person"] or who["name"]).split(" ")[0] or who["name"]
    why = (f"You get this because you sent this request. Reply to this email and it goes to {first}." if side == "sponsor"
           else f"You get this because your listing is open for requests. Reply to this email and it goes to {first}.")
    person = (who["person"] or who["name"], f"{who['role']}, {who['name']}" if who.get("role") else who["name"])
    email = mail.build(text, [text, *lines], (button, mail.app_link(href)), mail.contact_html(first, who["telegram"], who["email"]), note,
                       why=why, person=person, **more)
    email["replyTo"] = who["email"]
    await notify(to_org, text, href, c, email=email)


def _changes(before: dict, items: list[dict], returns: list[dict]) -> list[tuple[str, str]]:
    """What changed between two offers, line by line (design: Mail-changed-org): was … , now …; added; taken out."""
    out, old = [], {i.get("label"): i for i in (before.get("items") or [])}
    for i in items:
        o = old.pop(i.get("label"), None)
        if o is None:
            out.append((f"Added: {i.get('label')}", f"${float(i.get('value') or 0):,.0f}"))
        elif float(o.get("value") or 0) != float(i.get("value") or 0):
            out.append((i.get("label"), f"was ${float(o.get('value') or 0):,.0f}, now ${float(i.get('value') or 0):,.0f}"))
    out += [(f"Taken out: {k}", "") for k in old]
    ob = {x.get("label") for x in (before.get("returns") or [])}
    nb = {x.get("label") for x in returns}
    out += [(f"Added in return: {k}", "") for k in nb - ob] + [(f"Taken out in return: {k}", "") for k in ob - nb]
    t0, t1 = _total(before.get("items") or []), _total(items)
    if t0 != t1:
        out.append(("Total", f"was ${t0:,.0f}, now ${t1:,.0f}"))
    return out or [("Nothing in the lines", "only the words")]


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
            button = "See the offer"
        await _tell(c, {**r, "id": request_id}, side, text, lines[:1] if source != "telegram" else lines, button, words or None,
                    tables=[("What changed", _changes(offer["before"], items, returns))],
                    after="It's your turn. Nothing is agreed until you both say yes." if source != "telegram" else "", pre=words or text)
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
    """Agreed: the same email for both (design: Mail-agreed): what each side promised, so both keep the same record."""
    rr = await db.one("select items, returns from requests where id = %s", (request_id,), c)
    sp, org = await org_contact(r["sponsor_org_id"], c), await org_contact(r["org_id"], c)
    ev = await event_row(c, r["event_id"])
    total = _total(rr["items"] or [])
    first = (org["person"] or org["name"]).split(" ")[0]
    gives = [(i.get("label", ""), f"${float(i.get('value') or 0):,.0f}" + (f" · by {i['due']}" if i.get("due") else "")) for i in rr["items"] or []]
    back = [(i.get("label", ""), i.get("when") or i.get("note") or "") for i in rr["returns"] or []] or [("A short report after the event", "")]
    for to, href in ((r["org_id"], f"#/requests/{request_id}"), (r["sponsor_org_id"], f"#/inbox/{request_id}")):
        text = f"Agreed: {sp['name']} and {ev['name']}"
        await notify(to, text, href, c, email=mail.build(text, ["You both said yes. This is what each side promised, so keep this email."],
                                                         ("See the agreement", mail.app_link(href)), event=ev,
                                                         tables=[(f"{sp['name']} gives, ${total:,.0f}", gives), (f"{org['name']} gives", back)],
                                                         after=f"After the event, {first} sends a short report and {sp['name']} confirms it.",
                                                         why="You both get this same email, so you both have the same record.",
                                                         pre="What each side promised, with dates. Keep this email."))


async def event_changed(me: Me, request_id: str, kind: str, start: str | None, words: str) -> dict:
    """The organizer says the event moved to a new date, or was cancelled (design: Org-talking "Date moved or event
    cancelled?", then Sp-moved / Sp-cancelled). Cancelled closes the sponsorship for both, counting for neither; a new
    date waits for the sponsor to say it works."""
    words = str(words or "").strip()[:1000]
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if side != "organizer":
            fail("Only the organizer can change the event.", 403)
        if r["status"] not in ("talking", "agreed"):
            fail("You can change the date or cancel only while you talk or once you agreed.")
        ev = await db.one("select id, name, start_date, end_date from events where id = %s for update", (r["event_id"],), c)
        if kind == "off":
            await db.run("update requests set change = %s where id = %s", (db.J({"kind": "off", "words": words, "at": now_ms()}), request_id), c)
            await transition(c, request_id, "cancelled", side="organizer", user_id=me.user_id, note=words or "The event is cancelled")
            await _tell(c, r, "organizer", f"{ev['name']} is cancelled", ["The organizer cancelled the event. Nothing is left for you to do.",
                        "It doesn't count as a sponsorship for either of you, and what you would have given is back in your budget."], "Open the request", words or None)
        else:
            await _moved(c, me, r, ev, start, words, request_id)
    return await get_request(me, request_id)


async def _moved(c, me: Me, r: dict, ev: dict, start, words: str, request_id: str) -> None:
    import datetime as dt
    if True:  # noqa: SIM108 (kept as one block)
        try:
            new = dt.date.fromisoformat(str(start or "")[:10])
        except ValueError:
            fail("Choose the new first day.")
        was_s = ev["start_date"] if isinstance(ev["start_date"], dt.date) else (dt.date.fromisoformat(str(ev["start_date"])[:10]) if ev["start_date"] else None)
        was_e = ev["end_date"] if isinstance(ev["end_date"], dt.date) else (dt.date.fromisoformat(str(ev["end_date"])[:10]) if ev["end_date"] else was_s)
        if was_s and new == was_s:
            fail("That's the same date as before.")
        new_e = new + (was_e - was_s) if was_s and was_e else new
        await db.run("update events set start_date = %s, end_date = %s, date_kind = case when date_kind = 'not_fixed' then 'one' else date_kind end, updated_at = now() where id = %s",
                     (new, new_e, ev["id"]), c)
        ch = {"kind": "moved", "was": {"start": str(was_s) if was_s else None, "end": str(was_e) if was_e else None}, "now": {"start": str(new), "end": str(new_e)},
              "words": words, "at": now_ms(), "answer": None}
        await db.run("update requests set change = %s where id = %s", (db.J(ch), request_id), c)
        await activity("event_moved", org_id=me.org_id, user_id=me.user_id, data={"request": request_id, **ch}, c=c)
        await _tell(c, r, "organizer", f"{ev['name']} has a new date", [f"The event moved to {new.strftime('%d %b %Y').lstrip('0')}.",
                    "Does the new date work for you? Your agreement waits until you answer."], "Answer", words or None)


async def new_date_answer(me: Me, request_id: str, ok: bool) -> dict:
    """The sponsor answers "Does the new date work for you?" Yes keeps the agreement; no closes it for both."""
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        ch = r.get("change") or {}
        if side != "sponsor":
            fail("Only the sponsor answers this.", 403)
        if ch.get("kind") != "moved" or ch.get("answer"):
            fail("There's no new date to answer.")
        ch = {**ch, "answer": "yes" if ok else "no", "answered_at": now_ms()}
        await db.run("update requests set change = %s where id = %s", (db.J(ch), request_id), c)
        ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
        if ok:
            await _tell(c, r, "sponsor", f"The new date works for {ev}", ["The sponsor said the new date works. Your agreement stays as it is."], "Open what you agreed")
        else:
            if r["status"] in ("agreed", "talking"):
                await transition(c, request_id, "cancelled", side="sponsor", user_id=me.user_id, note="The new date doesn't work")
            await _tell(c, r, "sponsor", f"The new date doesn't work for {ev}", ["The sponsor can't do the new date, so this sponsorship is closed.", "Nothing counts against either of you."], "Find another sponsor")
    return await get_request(me, request_id)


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


async def ask_more(me: Me, request_id: str, text: str) -> dict:
    """Before confirming, the sponsor asks the organizer for something missing in the report."""
    text = str(text or "").strip()[:2000]
    if not text:
        fail("Write what you'd like them to add.")
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if side != "sponsor" or r["status"] != "done" or not r["report"] or (r["report"] or {}).get("confirmedAt"):
            fail("You can ask for more only on a report you haven't confirmed yet.")
        await db.run("update requests set report = report || %s, updated_at = now() where id = %s",
                     (db.J({"moreAsked": {"text": text, "at": now_ms()}}), request_id), c)
        await db.run("""insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source, note)
                        values (%s, 'done', 'done', 'sponsor', %s, 'web', 'Asked for more in the report')""", (request_id, me.user_id), c)
        who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
        ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
        await _tell(c, {**r, "id": request_id}, "sponsor", f"{who} asked for more in your report for {ev}.",
                    ["Add what they ask for, and send the report again. Then they can confirm it."], "Open the report", text)
    return await get_request(me, request_id)


async def update_report(me: Me, request_id: str, report: dict) -> dict:
    """The organizer sends the report again (after the sponsor asked for more), until it's confirmed."""
    async with db.tx() as c:
        r, side = await _load(c, me, request_id)
        if side != "organizer" or r["status"] != "done" or (r["report"] or {}).get("confirmedAt"):
            fail("This report can't be changed any more.")
        if not str(report.get("summary") or "").strip():
            fail("Add a short summary before you send.")
        proofs = [{k: v for k, v in (p or {}).items() if k != "preview"} for p in (report.get("proofs") or [])]
        if any(p.get("path") and not str(p["path"]).startswith(me.org_id + "/") for p in proofs):
            fail("Photos must be uploaded from your own account.")
        await db.run("update requests set report = %s, updated_at = now() where id = %s", (db.J({**report, "proofs": proofs, "sentAt": now_ms()}), request_id), c)
        who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
        ev = await db.val("select name from events where id = %s", (r["event_id"],), c)
        await _tell(c, {**r, "id": request_id}, "organizer", f"{who} sent the report for {ev} again.", ["Check what they added, then confirm it."], "Open the report")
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
        full = await db.one("select event_id, items from requests where id = %s", (q["id"],), c)
        who = await org_contact(q["org_id"], c)
        name = who["person"] or q["org"]
        import datetime as _dt
        made = q["created_at"] if isinstance(q["created_at"], _dt.datetime) else _dt.datetime.fromisoformat(str(q["created_at"]).replace("Z", "+00:00"))
        closes = (made + _dt.timedelta(days=14)).strftime("%d %B").lstrip("0")
        asks = [(i.get("label", ""), f"${float(i.get('value') or 0):,.0f}") for i in full["items"] or []]
        text = f"Still open: {q['ev']} asks for " + (", ".join(a for a, _ in asks[:2]) or "your support")
        await notify(q["sponsor_org_id"], text, f"#/inbox/{q['id']}", c, email=mail.build(
            text, [f"{name} from {q['org']} hoped for your answer. You haven't opened the request yet."], ("See the request", mail.app_link(f"#/inbox/{q['id']}")),
            event=await event_row(c, full["event_id"]), tables=[(f"They ask for ${_total(full['items'] or []):,.0f}", asks)],
            after=f"It closes by itself on {closes}. Not a fit? Say no kindly, so {name.split(' ')[0]} can ask someone else.",
            why=f"This is the only reminder we send. You get this because your listing is open for requests.", pre=f"You haven't opened it yet. It closes by itself on {closes}."))
    return len(rows)


async def return_unopened(c: AsyncConnection, days: int) -> int:
    """After `days` unopened: the organizer gets the request back (in the app and by email), whether or not it was paid."""
    rows = await db.all("""select r.id, r.org_id, r.paid_fc, e.name as ev, o.name as sp from requests r
                           join events e on e.id = r.event_id join orgs o on o.id = r.sponsor_org_id
                           where r.status = 'sent' and r.returned_at is null and r.created_at < now() - make_interval(days => %s)
                           for update of r skip locked""", (days,), c)
    for q in rows:
        await db.run("update requests set returned_at = now() where id = %s", (q["id"],), c)
        ev_id = await db.val("select event_id from requests where id = %s", (q["id"],), c)
        sp_org = await db.val("select sponsor_org_id from requests where id = %s", (q["id"],), c)
        left = int((await db.val("select fc from wallets where org_id = %s", (q["org_id"],), c) or 0) // 10)
        text = f"You have your request to {q['sp']} back"
        lines = [f"{q['sp']} didn't open it in {days} days. That isn't a no: they never read it." + (f" You can now send {left} {'request' if left == 1 else 'requests'}." if q["paid_fc"] else "")]
        await notify(q["org_id"], text, f"#/requests/{q['id']}", c, email=mail.build(
            text, lines, ("Choose who to ask next", mail.app_link(f"#/find?event={ev_id}")), picks=(f"These fit {q['ev']}", await other_sponsors(c, ev_id, sp_org)),
            after=f"Still want {q['sp']}? You can ask them again from the same page.", why="You get this because you sent this request.",
            pre=f"They didn't open it in {days} days. Use it for someone else."))
    return len(rows)
