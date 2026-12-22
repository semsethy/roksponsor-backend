"""People and organizations: the session, profile, company page, demo accounts, Telegram links, notifications."""
from __future__ import annotations

import re
import secrets

from .. import db
from ..auth import Me, dev_token
from ..config import settings
from .common import fail, need, notify, setting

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
        patch["telegram_username"] = re.sub(r"^@", "", str(body["telegramUsername"])).strip()[:64] or None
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


ORG_FIELDS = {"name": "name", "short": "short", "city": "city", "kindLabel": "kind_label", "size": "size", "about": "about", "policy": "policy", "cover": "cover"}


async def update_org(me: Me, body: dict) -> dict:
    async with db.tx() as c:
        for k, col in ORG_FIELDS.items():
            if k not in body:
                continue
            v = body[k]
            if col == "name" and not str(v or "").strip():
                fail("Add your organization's name.")
            await db.run(f"update orgs set {col} = %s where id = %s", (db.J(v) if col == "policy" else (str(v)[:2000] if v is not None else None), me.org_id), c)
    return await org_view(me.org_id, me.org_id)


async def get_org(me: Me, org_id: str) -> dict | None:
    return await org_view(org_id, me.org_id)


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


# ---------- Telegram ----------
async def telegram_link(me: Me, purpose: str) -> dict:
    purpose = "desk" if purpose == "desk" else "person"
    if purpose == "desk":
        need(me, "sponsor")
    token = secrets.token_urlsafe(24)   # Telegram allows A–Z a–z 0–9 _ - up to 64 characters
    async with db.tx() as c:
        await db.run("insert into telegram_link_tokens (token, user_id, org_id, purpose) values (%s, %s, %s, %s)", (token, me.user_id, me.org_id, purpose), c)
        if purpose == "desk":
            await db.run("update orgs set desk_status = 'waiting' where id = %s and desk_status <> 'connected'", (me.org_id,), c)
    kind = "startgroup" if purpose == "desk" else "start"
    return {"token": token, "url": f"https://t.me/{settings.telegram_bot_username}?{kind}={token}"}


async def cancel_desk(me: Me) -> None:
    need(me, "sponsor")
    await db.run("update orgs set desk_status = 'none', desk_chat_id = null, desk_group_name = null, desk_connected_at = null where id = %s", (me.org_id,))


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
                  (select desk_status || coalesce(desk_group_name, '') from orgs where id = %(o)s) as desk,
                  (select telegram_linked::text || coalesce(telegram_username, '') from profiles where id = %(u)s) as tg""",
        {"o": me.org_id, "u": me.user_id})
    return {"stamp": "|".join(str(v) for v in r.values())}


__all__ = ["session", "update_profile", "update_org", "get_org", "demo_accounts", "dev_sign_in", "telegram_link", "cancel_desk",
           "notifications", "mark_read", "changes", "notify"]
