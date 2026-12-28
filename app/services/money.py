"""Credits (organizers), plans and budget (sponsors).

Payments are SIMULATED until a payment provider is connected (settings.simulated_payments). The provider's webhook
should call add_credits() and schedule real invoices; buy_pack() then refuses.
"""
from __future__ import annotations

from psycopg import AsyncConnection

from .. import db
from ..auth import Me
from .common import fail, need, setting

PLANS = ("explorer", "starter", "professional", "enterprise")


async def add_credits(c: AsyncConnection, org_id: str, n: int, text: str, *, request_id: str | None = None, ref: str | None = None) -> int:
    await db.run("insert into wallets (org_id, fc) values (%s, 0) on conflict do nothing", (org_id,), c)
    bal = await db.val("update wallets set fc = fc + %s where org_id = %s returning fc", (n, org_id), c)
    if bal < 0:
        fail("Not enough credits.")
    await db.run("insert into credit_ledger (org_id, n, balance, text, request_id, payment_ref) values (%s, %s, %s, %s, %s, %s)",
                 (org_id, n, bal, text, request_id, ref), c)
    return bal


async def refund_unopened(c: AsyncConnection, org_id: str | None = None) -> int:
    """Requests never opened within the refund window get their credits back, once."""
    days = int(await setting("refund_days", c))
    rows = await db.all("""select r.id, r.org_id, r.paid_fc, e.name as ev, o.name as sp from requests r
                           join events e on e.id = r.event_id join orgs o on o.id = r.sponsor_org_id
                           where r.status = 'sent' and r.paid_fc > 0 and not r.refunded and r.created_at < now() - make_interval(days => %s)
                             and (%s::uuid is null or r.org_id = %s::uuid)
                           for update of r""", (days, org_id, org_id), c)
    for q in rows:
        await add_credits(c, q["org_id"], q["paid_fc"], f"Refund: {q['sp']} didn't open {q['ev']} in {days} days", request_id=q["id"])
        await db.run("update requests set refunded = true where id = %s", (q["id"],), c)
    return len(rows)


async def wallet(me: Me) -> dict | None:
    if me.role != "organizer":
        return None
    async with db.tx() as c:
        await refund_unopened(c, me.org_id)
    fc = await db.val("select fc from wallets where org_id = %s", (me.org_id,)) or 0
    ledger = await db.all("select at, text, n, balance, request_id from credit_ledger where org_id = %s order by at desc, id desc limit 100", (me.org_id,))
    per = int(await setting("per_request_fc"))
    return {"fc": fc, "ledger": ledger, "perRequest": per, "requestsLeft": fc // per}


async def buy_pack(me: Me, pack_id: str) -> dict:
    need(me, "organizer")
    if not await setting("simulated_payments"):
        fail("Buy credits through the payment page.")
    pack = next((p for p in await setting("packs") if p["id"] == pack_id), None)
    if not pack:
        fail("Pick a pack.")
    bonus = f" (+{pack['bonus']} bonus)" if pack["bonus"] else ""
    async with db.tx() as c:
        await add_credits(c, me.org_id, pack["fc"] + pack["bonus"], f"Bought {pack['fc']} FC for ${pack['price']}{bonus}", ref="simulated")
    return await wallet(me)


async def billing(me: Me) -> dict:
    need(me, "sponsor")
    b = await db.one("select plan, next_plan, renews_on from billing where org_id = %s", (me.org_id,)) or {"plan": "explorer", "next_plan": None, "renews_on": None}
    invoices = await db.all("""select i.at, i.plan, i.amount, i.status, p.receipt from invoices i left join payments p on p.provider_ref = i.payment_ref
                               where i.org_id = %s order by i.at desc""", (me.org_id,))
    team = await db.val("select count(*) from profiles where org_id = %s", (me.org_id,))
    listings = await db.val("select count(*) from listings where org_id = %s and published", (me.org_id,))
    screened = await db.val("select count(*) from requests where sponsor_org_id = %s and created_at >= date_trunc('month', now())", (me.org_id,))
    return {**b, "invoices": invoices, "screened": screened, "team": team, "listings": listings}


async def schedule_plan(me: Me, plan: str) -> dict:
    need(me, "sponsor")
    if plan not in PLANS:
        fail("Pick a plan.")
    async with db.tx() as c:
        await db.run("insert into billing (org_id) values (%s) on conflict do nothing", (me.org_id,), c)
        await db.run("update billing set next_plan = case when %s = plan then null else %s end where org_id = %s", (plan, plan, me.org_id), c)
    return await billing(me)


async def budget(me: Me) -> dict:
    need(me, "sponsor")
    b = await db.one("select period, cash, inkind, since from listing_budgets where org_id = %s", (me.org_id,))
    gives = await db.val("select gives from listings where org_id = %s", (me.org_id,)) or []
    rows = await db.all("""select items, agreed, updated_at, extract(epoch from updated_at) * 1000 as updated_ms from requests
                           where sponsor_org_id = %s and status in ('agreed', 'done')""", (me.org_id,))
    since_ms = None
    if b:
        since_ms = await db.val("select extract(epoch from since) * 1000 from listing_budgets where org_id = %s", (me.org_id,))
    used_cash = used_inkind = 0.0
    for r in rows:
        at = (r["agreed"] or {}).get("at") or r["updated_ms"]
        if since_ms and at and float(at) < float(since_ms):
            continue
        for i in r["items"] or []:
            cat = next((g.get("category") for g in gives if g.get("id") == i.get("giveId")), None)
            v = float(i.get("value") or 0)
            if cat == "cash" or str(i.get("label", "")).lower() == "cash":
                used_cash += v
            else:
                used_inkind += v
    cash, inkind = float(b["cash"]) if b else 0.0, float(b["inkind"]) if b else 0.0
    total = cash + inkind
    return {"period": b["period"] if b else "", "cash": cash, "inkind": inkind, "since": b["since"] if b else None,
            "usedCash": used_cash, "usedInkind": used_inkind, "total": total, "left": max(0.0, total - used_cash - used_inkind)}


async def set_budget(me: Me, body: dict) -> dict:
    need(me, "sponsor")
    if not await db.val("select 1 from listings where org_id = %s", (me.org_id,)):
        fail("Set up your listing first, then add your budget.")
    num = lambda v: max(0.0, float(v or 0)) if str(v or "0").replace(".", "", 1).isdigit() else 0.0  # noqa: E731
    await db.run("""insert into listing_budgets (org_id, period, cash, inkind) values (%s, %s, %s, %s)
                    on conflict (org_id) do update set period = excluded.period, cash = excluded.cash, inkind = excluded.inkind""",
                 (me.org_id, str(body.get("period") or "").strip() or "This quarter", num(body.get("cash")), num(body.get("inkind"))))
    return await budget(me)
