"""People and organizations: the session, profile, company page, demo accounts and notifications."""
from __future__ import annotations

import re

from .. import db
from ..auth import Me, dev_token
from ..config import settings
from . import mail
from .common import activity, fail, need, notify, setting

DEMO_PASSWORD = "demo1234"   # shared, published password of the seeded demo accounts (public/js/config.js DEMO)


async def org_view(org_id: str, viewer_org: str) -> dict | None:
    return await db.val("select org_view(%s, %s)", (org_id, viewer_org))


async def session(me: Me) -> dict:
    profile = await db.one("select * from profiles where id = %s", (me.user_id,))
    profile.pop("telegram_user_id", None)
    profile.pop("demo_key", None)
    return {"profile": profile, "org": await org_view(me.org_id, me.org_id)}


async def update_profile(me: Me, body: dict) -> dict:
    patch: dict = {}
    if body.get("currency"):
        patch["currency"] = "KHR" if body["currency"] == "KHR" else "USD"
    if body.get("name") is not None and str(body["name"]).strip():
        patch["name"] = str(body["name"]).strip()[:120]
    if body.get("telegramUsername") is not None:
        tg = mail.clean_telegram(body["telegramUsername"])
        if tg and mail.telegram_problem(tg):
            fail(mail.telegram_problem(tg))
        patch["telegram_username"] = tg or None
    if body.get("phone") is not None:
        patch["phone"] = str(body["phone"]).strip()[:40] or None
    async with db.tx() as c:
        for k, v in patch.items():
            await db.run(f"update profiles set {k} = %s where id = %s", (v, me.user_id), c)
        if "name" in patch:
            await db.run("update orgs set contact_public = coalesce(contact_public, '{}') || jsonb_build_object('name', %s::text) where id = %s",
                         (patch["name"], me.org_id), c)
        if "telegram_username" in patch or "phone" in patch:
            await db.run("insert into org_contacts (org_id) values (%s) on conflict do nothing", (me.org_id,), c)
            if "telegram_username" in patch:
                await db.run("update org_contacts set telegram = %s where org_id = %s", (patch["telegram_username"], me.org_id), c)
            if "phone" in patch:
                await db.run("update org_contacts set phone = %s where org_id = %s", (patch["phone"], me.org_id), c)
    return await session(me)


ORG_FIELDS = {"name": "name", "short": "short", "city": "city", "kindLabel": "kind_label", "size": "size", "about": "about", "policy": "policy", "cover": "cover", "web": "web", "logo": "logo", "replyDays": "reply_days"}


async def update_org(me: Me, body: dict) -> dict:
    async with db.tx() as c:
        for k, col in ORG_FIELDS.items():
            if k not in body:
                continue
            v = body[k]
            if col == "name" and not str(v or "").strip():
                fail("Add your organization's name.")
            if col in ("logo", "cover") and v and not (str(v).startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "img/", "https://")) and len(str(v)) <= 400_000):
                fail("Use a PNG or JPG picture, up to 300 KB.")
            limit = 400_000 if col in ("logo", "cover") else 2000
            if col == "reply_days":
                await db.run("update orgs set reply_days = %s where id = %s", (max(1, min(30, int(v or 3))), me.org_id), c)
                continue
            await db.run(f"update orgs set {col} = %s where id = %s", (db.J(v) if col == "policy" else (str(v)[:limit] if v is not None else None), me.org_id), c)
        if "contactRole" in body:
            await db.run("update orgs set contact_public = coalesce(contact_public, '{}') || jsonb_build_object('role', %s::text) where id = %s",
                         (str(body["contactRole"] or "")[:120], me.org_id), c)
        if "contactEmail" in body:
            await db.run("insert into org_contacts (org_id) values (%s) on conflict do nothing", (me.org_id,), c)
            await db.run("update org_contacts set email = %s where org_id = %s", (str(body["contactEmail"] or "")[:200] or None, me.org_id), c)
    return await org_view(me.org_id, me.org_id)


async def get_org(me: Me, org_id: str) -> dict | None:
    return await org_view(org_id, me.org_id)


# ---------- the team (Sp-company): invite by work email; they join when they first sign in with it ----------
TEAM_ROLES = ("Say yes or no", "Only look")


async def team_invite(me: Me, email: str, role: str) -> dict:
    from .money import billing as _billing
    email = str(email or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        fail("Type a full email, like name@company.com.")
    role = role if role in TEAM_ROLES else TEAM_ROLES[0]
    async with db.tx() as c:
        team = await db.val("select team from orgs where id = %s for update", (me.org_id,), c) or []
        if any(m.get("email") == email for m in team) or await db.val("select 1 from profiles where lower(email) = %s and org_id = %s", (email, me.org_id), c):
            fail("You already invited this person.")
        plan = await db.val("select plan from billing where org_id = %s", (me.org_id,), c) or "explorer"
        seats = {"explorer": 1, "starter": 2, "professional": 5, "enterprise": 20}.get(plan, 1)
        people = await db.val("select count(*) from profiles where org_id = %s", (me.org_id,), c) + sum(1 for m in team if m.get("wait"))
        if people >= seats:
            fail("Your plan has no room for another person. See the plans.")
        team = [*team, {"name": email, "email": email, "role": role, "mark": email[:2].upper(), "wait": True}]
        await db.run("update orgs set team = %s where id = %s", (db.J(team), me.org_id), c)
        who = await db.val("select name from orgs where id = %s", (me.org_id,), c)
        await db.run("insert into notifications (org_id, text, href, email) values (%s, %s, %s, %s)",
                     (me.org_id, f"You invited {email} to {who}", "#/company", db.J({**mail.build(f"{who} invited you to RokSponsor", [f"{who} invited you to answer sponsorship requests with them on RokSponsor.", "Sign in with Google using this email address, and you join their team."], ("Open RokSponsor", mail.app_link("#/"))), "to": [email]})), c)
    return await org_view(me.org_id, me.org_id)


async def team_change(me: Me, email: str, role: str | None = None, remove: bool = False) -> dict:
    async with db.tx() as c:
        team = await db.val("select team from orgs where id = %s for update", (me.org_id,), c) or []
        team = [m for m in team if not (remove and (m.get("email") or m.get("name")) == email)]
        if role in TEAM_ROLES:
            team = [{**m, "role": role} if (m.get("email") or m.get("name")) == email else m for m in team]
        await db.run("update orgs set team = %s where id = %s", (db.J(team), me.org_id), c)
    return await org_view(me.org_id, me.org_id)


# ---------- finishing sign-up (people who signed in with Google, or any account without an organization yet) ----------
async def complete_signup(user, body: dict) -> dict:
    """Create the person's organization and profile: what the sign-up trigger does for email sign-ups, for people who
    came in through Google (Google tells us their email and name, not whether they organize events or sponsor them)."""
    from ..auth import forget_profile, me_for
    role = body.get("role")
    org_name = str(body.get("orgName") or "").strip()[:200]
    name = str(body.get("name") or user.name or (user.email or "").split("@")[0]).strip()[:120]
    if role not in ("organizer", "sponsor"):
        fail("Choose organizer or sponsor.")
    if not org_name:
        fail("Add your company name." if role == "sponsor" else "Add your organization name.")
    if not name:
        fail("Add your name.")
    words = org_name.split()
    mark = (words[0][:1] + words[1][:1] if len(words) > 1 else words[0][:2]).upper()
    async with db.tx() as c:
        if await db.val("select 1 from profiles where id = %s", (user.id,), c):
            fail("Your account is already set up. Sign in again.", 409)
        invited = await db.one("""select id, kind::text as kind, team from orgs where team @> %s::jsonb limit 1""", (db.J([{"email": (user.email or "").lower(), "wait": True}]),), c)
        if invited:   # a teammate invited them: they join that company
            team = [{**m, "wait": False, "name": name} if m.get("email") == (user.email or "").lower() else m for m in invited["team"]]
            await db.run("update orgs set team = %s where id = %s", (db.J(team), invited["id"]), c)
            await db.run("insert into profiles (id, org_id, role, name, email) values (%s, %s, %s, %s, %s)", (user.id, invited["id"], invited["kind"], name, user.email), c)
            await activity("joined_team", org_id=invited["id"], user_id=user.id, data={}, c=c)
            forget_profile(user.id)
            return await session(await me_for(user))
        org_id = await db.val(
            """insert into orgs (kind, name, short, mark, color, city, contact_public, team, reply_days)
               values (%s, %s, %s, %s, %s, 'Phnom Penh', %s, %s, %s) returning id""",
            (role, org_name, org_name, mark, "#0E8F5A" if role == "sponsor" else "#0F1A16", db.J({"name": name, "role": ""}),
             db.J([{"name": name, "role": "Owner", "mark": name[:2].upper()}] if role == "sponsor" else []), 3 if role == "sponsor" else None), c)
        await db.run("insert into org_contacts (org_id, email) values (%s, %s)", (org_id, user.email), c)
        await db.run("insert into profiles (id, org_id, role, name, email) values (%s, %s, %s, %s, %s)", (user.id, org_id, role, name, user.email), c)
        if role == "organizer":
            welcome = int(await setting("welcome_fc", c))
            await db.run("insert into wallets (org_id, fc) values (%s, %s)", (org_id, welcome), c)
            await db.run("insert into credit_ledger (org_id, n, balance, text) values (%s, %s, %s, 'Welcome credits')", (org_id, welcome, welcome), c)
        else:
            await db.run("insert into billing (org_id) values (%s)", (org_id,), c)
        await activity("signed_up", org_id=org_id, user_id=user.id, data={"role": role, "via": "complete_signup"}, c=c)
    forget_profile(user.id)
    return await session(await me_for(user))


# ---------- demo accounts ----------
async def demo_accounts() -> list[dict]:
    if not await setting("demo_accounts"):
        return []
    return await db.all("""select p.demo_key, p.name, p.email, p.role::text as role, o.id as org_id, o.name as org_name, o.mark, o.color
                           from profiles p join orgs o on o.id = p.org_id where p.demo and p.demo_key is not null order by p.role, o.name""")


async def dev_sign_in(email: str, password: str) -> dict:
    """Local development only (DEV_AUTH=true): demo accounts sign in with the shared demo password."""
    if not settings.dev_auth:
        fail("Sign in through Supabase.", 404)
    p = await db.one("select id, email from profiles where lower(email) = lower(%s) and demo", (str(email).strip(),))
    if not p or password != DEMO_PASSWORD:
        fail("That email and password don't match. Demo accounts use the password demo1234.", 401)
    return {"access_token": dev_token(p["id"], p["email"]), "user": {"id": p["id"], "email": p["email"]}}


# ---------- notifications and change polling ----------
async def notifications(me: Me) -> list[dict]:
    return await db.all("select id, org_id, text, href, read, at from notifications where org_id = %s order by at desc, id desc limit 20", (me.org_id,))


async def mark_read(me: Me) -> None:
    await db.run("update notifications set read = true where org_id = %s and not read", (me.org_id,))


async def changes(me: Me) -> dict:
    """A cheap fingerprint of everything this person sees. The browser polls it and reloads when it changes."""
    r = await db.one(
        """select (select max(updated_at) from requests where org_id = %(o)s or sponsor_org_id = %(o)s) as requests,
                  (select max(id) from notifications where org_id = %(o)s) as notifications,
                  (select count(*) from notifications where org_id = %(o)s and not read) as unread,
                  (select max(updated_at) from suggestions where org_id = %(o)s) as suggestions,
                  (select count(*) from approvals where org_id = %(o)s and status = 'pending') as approvals,
                  (select coalesce(telegram_username, '') from profiles where id = %(u)s) as tg""",
        {"o": me.org_id, "u": me.user_id})
    return {"stamp": "|".join(str(v) for v in r.values())}


__all__ = ["session", "update_profile", "update_org", "get_org", "demo_accounts", "dev_sign_in",
           "notifications", "mark_read", "changes", "notify"]
