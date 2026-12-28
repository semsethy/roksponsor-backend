"""Payments: organizers buy requests (credits), sponsors pay their monthly plan. KHQR or bank card.

One payment = one row in `payments`: what it buys, the amount (always worked out here, never taken from the browser),
the way (khqr or card), and its status: pending → paid, failed or expired. A KHQR code lasts 10 minutes.

No payment provider is connected yet. Until one is, payments run in TEST MODE (settings.simulated_payments):
the page shows a sample code, and its test buttons call `test_result` to mark it paid or refused. To go live:
1. sign up with a KHQR provider (Bakong / your bank) and a card provider, and put their keys in the environment;
2. in `create`, ask the provider for the code or the card page and store its reference in `provider_ref`;
3. point the provider's webhook at POST /v1/payments/webhook (signed with PAYMENT_WEBHOOK_SECRET) and call `settle`;
4. set simulated_payments to false. `test_result` then refuses, and nothing is paid without the provider.
"""
from __future__ import annotations

import hmac
import os
from functools import lru_cache

from .. import db
from ..auth import Me
from .common import fail, setting
from .money import add_credits, PLANS

PACKS = {5: 5.0, 12: 10.0, 26: 20.0, 50: 35.0}           # requests → dollars; keep in step with the design's Pricing
SINGLE = 1.5                                               # one request on its own
PLAN_PRICE = {"explorer": 0.0, "starter": 39.0, "professional": 99.0, "enterprise": 249.0}
CODE_SECONDS = 600


@lru_cache(maxsize=1)
def _costs(top: int = 130) -> list[float]:
    """The cheapest way to get exactly n requests: packs first, then single ones (as the design shows it)."""
    c = [0.0]
    for i in range(1, top + 1):
        c.append(min([c[i - 1] + SINGLE] + [c[i - k] + p for k, p in PACKS.items() if k <= i]))
    return c


def price_for(n: int) -> float:
    if not 1 <= n <= 100:
        fail("You can buy from 1 to 100 requests at once.")
    return round(_costs()[n], 2)


def _ms(t) -> int | None:
    if not t:
        return None
    if isinstance(t, (int, float)):
        return int(t)
    if isinstance(t, str):
        from datetime import datetime
        t = datetime.fromisoformat(t.replace("Z", "+00:00"))
    return int(t.timestamp() * 1000)


def _out(p: dict) -> dict:
    return {"id": str(p["id"]), "what": p["what"], "n": p["n"], "plan": p["plan"], "amount": float(p["amount"]), "way": p["way"], "status": p["status"],
            "createdAt": _ms(p["created_at"]), "expiresAt": _ms(p["expires_at"]), "paidAt": _ms(p["paid_at"]), "receipt": p["receipt"], "test": bool(p["test"])}


async def create(me: Me, body: dict) -> dict:
    way = body.get("way") or "khqr"
    if way not in ("khqr", "card"):
        fail("Pay with KHQR or a bank card.")
    if body.get("what") == "plan":
        if me.role != "sponsor":
            fail("Only sponsors have a plan.")
        plan = body.get("plan") or ""
        if plan not in PLANS or not PLAN_PRICE.get(plan):
            fail("Pick a paid plan.")
        what, n, amount = "plan", None, PLAN_PRICE[plan]
    else:
        if me.role != "organizer":
            fail("Only organizers buy requests.")
        what, n, plan = "credits", int(body.get("n") or 0), None
        amount = price_for(n)
    test = bool(await setting("simulated_payments"))
    if not test:
        fail("Payments aren't connected yet. Ask the RokSponsor team.", 503)
    row = await db.one("""insert into payments (org_id, user_id, what, n, plan, amount, way, status, expires_at, test)
                          values (%s, %s, %s, %s, %s, %s, %s, 'pending', case when %s = 'khqr' then now() + make_interval(secs => %s) end, %s)
                          returning *""", (me.org_id, me.user_id, what, n, plan, amount, way, way, CODE_SECONDS, test))
    return _out(row)


async def get(me: Me, payment_id: str) -> dict:
    p = await db.one("select * from payments where id = %s and org_id = %s", (payment_id, me.org_id))
    if not p:
        fail("Payment not found", 404)
    if p["status"] == "pending" and p["expires_at"] and await db.val("select now() > %s", (p["expires_at"],)):
        p = await db.one("update payments set status = 'expired' where id = %s returning *", (payment_id,))
    return _out(p)


async def settle(payment_id: str, ok: bool, provider_ref: str | None = None) -> dict:
    """The one place a payment becomes paid: credits go in, or the plan starts. Safe to call twice."""
    async with db.tx() as c:
        p = await db.one("select * from payments where id = %s for update", (payment_id,), c)
        if not p:
            fail("Payment not found", 404)
        if p["status"] != "pending":
            return _out(p)
        if not ok:
            return _out(await db.one("update payments set status = 'failed' where id = %s returning *", (payment_id,), c))
        no = "RS-" + str(await db.val("select nextval('receipt_no')", (), c)).zfill(5)
        ref = provider_ref or ("test-" + str(p["id"])[:8])
        if p["what"] == "credits":
            per = int(await setting("per_request_fc", c))
            words = "a pack of" if p["n"] in PACKS else ""
            await add_credits(c, str(p["org_id"]), p["n"] * per, f"Bought {words + ' ' if words else ''}{p['n']} {'request' if p['n'] == 1 else 'requests'} for ${float(p['amount']):,.2f}", ref=ref)
        else:
            await db.run("insert into billing (org_id) values (%s) on conflict do nothing", (p["org_id"],), c)
            await db.run("""update billing set plan = %s, next_plan = null, renews_on = (current_date + interval '1 month')::date where org_id = %s""", (p["plan"], p["org_id"]), c)
            await db.run("insert into invoices (org_id, plan, amount, status, payment_ref) values (%s, %s, %s, 'paid', %s)", (p["org_id"], p["plan"], p["amount"], ref), c)
        return _out(await db.one("update payments set status = 'paid', paid_at = now(), receipt = %s, provider_ref = %s where id = %s returning *", (no, ref, payment_id), c))


async def test_result(me: Me, payment_id: str, ok: bool) -> dict:
    """TEST MODE only: the page's test buttons stand in for the bank."""
    if not await setting("simulated_payments"):
        fail("Test payments are off.", 403)
    await get(me, payment_id)            # yours, and not expired
    return await settle(payment_id, ok)


def webhook_ok(signature: str, body: bytes) -> bool:
    secret = os.environ.get("PAYMENT_WEBHOOK_SECRET", "")
    if not secret:
        return False
    want = hmac.new(secret.encode(), body, "sha256").hexdigest()
    return hmac.compare_digest(want, signature or "")
