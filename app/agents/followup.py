"""The follow-up agent: notices requests that have gone quiet, drafts a polite nudge, and waits for the organizer's OK.

    scan (worker, hourly) ──► for each quiet request:
        load ──► decide (code) ──► draft (AI, typed) ──► check (code) ──► pause for approval ──► END
    approve (organizer, in the app) ──► send to the sponsor (in-app + email) ──► record

* "Quiet": sent or opened, no change for FOLLOW_UP_AFTER_DAYS days, fewer than FOLLOW_UP_MAX nudges, and the event
  hasn't happened yet. One pending draft per request at most.
* The pause is the `approvals` row: the agent's state is saved in Postgres, and it continues only when a person
  approves (possibly after editing the text) or dismisses it. Nothing is sent without that.
* The draft is checked like every AI text: no invented numbers, short, with a plain fallback if the AI fails.
"""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, StateGraph

from .. import db, rules
from ..auth import Me
from ..config import settings
from ..graphs.request import _j, event_block
from ..jobs import enqueue, handler
from ..schemas import TextDraft
from ..services import mail
from ..services.common import activity, fail, need, notify
from .. import llm


class State(TypedDict, total=False):
    request_id: str
    r: dict
    ok: bool
    why: str
    text: str
    approval_id: str


QUIET = """r.status in ('sent', 'opened') and not r.refunded and r.updated_at < now() - make_interval(days => %(days)s)
           and r.nudges < %(max)s and (r.last_nudge_at is null or r.last_nudge_at < now() - make_interval(days => %(days)s))
           and not exists (select 1 from approvals a where a.request_id = r.id and a.status = 'pending')
           and (e.start_date is null or e.start_date > current_date) and not e.past"""


async def load(s: State) -> State:
    r = await db.one("""select r.id, r.org_id, r.sponsor_org_id, r.status::text as status, r.items, r.note, r.nudges,
                               extract(day from now() - r.updated_at)::int as quiet_days, e.name as event, e.start_date, e.description, e.guests,
                               so.name as sponsor, oo.name as organizer
                        from requests r join events e on e.id = r.event_id join orgs so on so.id = r.sponsor_org_id join orgs oo on oo.id = r.org_id
                        where r.id = %s""", (s["request_id"],))
    return {"r": r or {}}


async def decide(s: State) -> State:
    r = s["r"]
    if not r:
        return {"ok": False, "why": "gone"}
    still = await db.val(f"select 1 from requests r join events e on e.id = r.event_id where r.id = %(id)s and {QUIET}",
                         {"id": r["id"], "days": settings.follow_up_after_days, "max": settings.follow_up_max})
    return {"ok": bool(still), "why": "" if still else "not quiet any more"}


def fallback(r: dict) -> str:
    seen = "opened your request" if r["status"] == "opened" else "had a chance to look at our request"
    day = ""
    if r.get("start_date"):
        from datetime import date
        d = date.fromisoformat(str(r["start_date"])[:10])
        day = f"{d.day} {d:%B %Y}"
    when = f" The event is on {day}, so we're planning the details now." if day else ""
    return f"Hi {r['sponsor']}, we wanted to check whether you've {seen} for {r['event']}.{when} Happy to answer any questions or adjust the package."


async def draft(s: State) -> State:
    if not s.get("ok"):
        return {}
    r = s["r"]
    task = (f"Write a short, polite follow-up (2–3 sentences) from {r['organizer']} to {r['sponsor']} about their sponsorship request for {r['event']}. "
            f"The sponsor has {'opened it but not replied' if r['status'] == 'opened' else 'not opened it yet'} after {r['quiet_days']} days. "
            "Offer to answer questions or adjust the package. No pressure, no new facts, no greeting line beyond the name, no sign-off.")
    ctx = f"<request>\n{_j({'event': r['event'], 'event_date': str(r.get('start_date') or ''), 'asking_for': r.get('items'), 'note': r.get('note')})}\n</request>"
    try:
        text = (await llm.ask(TextDraft, task, ctx)).text.strip()
    except Exception:
        text = ""
    return {"text": text}


async def check(s: State) -> State:
    if not s.get("ok"):
        return {}
    r, t = s["r"], s.get("text") or ""
    sources = [r["event"], r["sponsor"], r["organizer"], str(r.get("start_date") or ""), _j(r.get("items")), r.get("note"), str(r["quiet_days"])]
    # a follow-up that names some other company (e.g. a copy-paste from another request) is never sent
    others = await db.all("select name, short from orgs where name not in (%s, %s)", (r["sponsor"], r["organizer"]))
    names = {x for o in others for x in (o["name"], o["short"]) if x and len(x) > 3} - {r["sponsor"], r["organizer"]}
    wrong_org = any(n.lower() in t.lower() for n in names if n.lower() not in r["sponsor"].lower() and n.lower() not in r["organizer"].lower())
    if not t or len(t) > 600 or rules.invents_numbers(t, sources) or wrong_org:
        t = fallback(r)
    return {"text": t}


async def pause(s: State) -> State:
    """Save the agent's state as an approval and stop here until a person decides."""
    if not s.get("ok"):
        return {}
    r = s["r"]
    reason = f"{r['sponsor']} hasn't {'replied' if r['status'] == 'opened' else 'opened it'} in {r['quiet_days']} days."
    row = await db.one("""insert into approvals (org_id, kind, request_id, draft) values (%s, 'follow_up', %s, %s)
                          on conflict (request_id, kind) where status = 'pending' do nothing returning id""",
                       (r["org_id"], r["id"], db.J({"text": s["text"], "reason": reason, "sponsor": r["sponsor"], "event": r["event"]})))
    if row:
        await notify(r["org_id"], f"A follow-up to {r['sponsor']} about {r['event']} is ready for your OK.", f"#/requests/{r['id']}")
        await activity("follow_up_drafted", org_id=r["org_id"], ref_id=r["id"], data={"quiet_days": r["quiet_days"], "status": r["status"]})
    return {"approval_id": row and row["id"]}


def build():
    g = StateGraph(State)
    for name, fn in (("load", load), ("decide", decide), ("draft", draft), ("check", check), ("pause", pause)):
        g.add_node(name, fn)
    g.set_entry_point("load")
    for a, b in (("load", "decide"), ("decide", "draft"), ("draft", "check"), ("check", "pause")):
        g.add_edge(a, b)
    g.add_edge("pause", END)
    return g.compile()


graph = build()


@handler("follow_up_scan")
async def scan(payload: dict):
    rows = await db.all(f"select r.id from requests r join events e on e.id = r.event_id where {QUIET} limit 200",
                        {"days": settings.follow_up_after_days, "max": settings.follow_up_max})
    for r in rows:
        await enqueue("follow_up_draft", {"request_id": r["id"]}, dedupe_key=f"follow_up:{r['id']}")
    return {"quiet": len(rows)}


@handler("follow_up_draft")
async def draft_one(payload: dict):
    out = await graph.ainvoke({"request_id": payload["request_id"]})
    return {"approval": out.get("approval_id"), "skipped": out.get("why") or None}


# ---------- the person decides ----------
async def pending(me: Me) -> list[dict]:
    return await db.all("""select a.id, a.kind, a.request_id, a.status, a.draft, a.created_at from approvals a
                           where a.org_id = %s and a.status = 'pending' order by a.created_at desc""", (me.org_id,))


async def approve(me: Me, approval_id: str, text: str | None) -> dict:
    need(me, "organizer")
    async with db.tx() as c:
        a = await db.one("select * from approvals where id = %s and org_id = %s and status = 'pending' for update", (approval_id, me.org_id), c)
        if not a:
            fail("That follow-up was already sent or dismissed.", 404)
        r = await db.one("""select r.id, r.sponsor_org_id, r.status::text as status, e.name as event, o.name as organizer
                            from requests r join events e on e.id = r.event_id join orgs o on o.id = r.org_id where r.id = %s""", (a["request_id"],), c)
        if r["status"] not in ("sent", "opened"):
            await db.run("update approvals set status = 'expired', decided_at = now() where id = %s", (approval_id,), c)
            fail("The sponsor has already answered, so this follow-up wasn't sent.")
        final = str(text if text is not None else a["draft"].get("text") or "").strip()[:1000]
        if not final:
            fail("Write the message first.")
        await db.run("update approvals set status = 'sent', final_text = %s, decided_at = now(), decided_by = %s where id = %s",
                     (final, me.user_id, approval_id), c)
        await db.run("update requests set nudges = nudges + 1, last_nudge_at = now() where id = %s", (r["id"],), c)
        await db.run("""insert into request_status_history (request_id, from_status, to_status, by_side, by_user, source, note)
                        values (%s, %s, %s, 'organizer', %s, 'web', %s)""", (r["id"], r["status"], r["status"], me.user_id, "Follow-up sent: " + final[:300]), c)
        email = mail.build(f"Follow-up from {r['organizer']} about {r['event']}", [f"{r['organizer']} wrote about their request for {r['event']}:"],
                           ("Open the request", mail.app_link(f"#/inbox/{r['id']}")), "", final[:1500])
        email["replyTo"] = await db.val("select email from org_contacts where org_id = %s", (me.org_id,), c)
        await notify(r["sponsor_org_id"], f"Follow-up from {r['organizer']} about {r['event']}: {final[:200]}", f"#/inbox/{r['id']}", c, email=email)
        await activity("follow_up_sent", org_id=me.org_id, user_id=me.user_id, ref_id=r["id"],
                       data={"edited": final != (a["draft"].get("text") or "").strip(), "status": r["status"]}, c=c)
    return {"ok": True}


async def dismiss(me: Me, approval_id: str) -> dict:
    need(me, "organizer")
    n = await db.run("update approvals set status = 'dismissed', decided_at = now(), decided_by = %s where id = %s and org_id = %s and status = 'pending'",
                     (me.user_id, approval_id, me.org_id))
    if not n:
        fail("That follow-up was already sent or dismissed.", 404)
    await db.run("update requests set last_nudge_at = now() where id = (select request_id from approvals where id = %s)", (approval_id,))
    await activity("follow_up_dismissed", org_id=me.org_id, user_id=me.user_id, ref_id=approval_id)
    return {"ok": True}


__all__ = ["graph", "scan", "draft_one", "pending", "approve", "dismiss", "event_block"]
