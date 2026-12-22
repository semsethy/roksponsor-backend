"""The RokSponsor Telegram bot, inside the backend.

* webhook(): Telegram calls POST /telegram/webhook for every update (register it once with setWebhook).
    /start <token> in a private chat  → links that person's Telegram to their account
    /start <token> in a group         → connects a sponsor's staff group as their "desk"
    bot removed from the desk group   → the desk goes back to "none"
    /requests                         → the person's 5 latest requests
* deliver_notifications(): the worker sends unsent in-app notifications to the people and desk of that org.
* open_talk(): when a sponsor is interested, opens a topic in their desk (or gives them the organizer's t.me link).
* send_to_org(): used by agents (e.g. an approved follow-up) to reach an org's people and desk.
"""
from __future__ import annotations

import html
import logging
import re

import httpx

from .. import db
from ..auth import Me
from ..config import settings

log = logging.getLogger("roksponsor.telegram")
STATUS = {"sent": "Sent", "opened": "Opened", "talking": "Talking", "agreed": "Agreed", "done": "Done", "not_a_fit": "Not a fit", "withdrawn": "Withdrawn"}
sent_log: list[dict] = []   # tests read what would have been sent when there is no bot token


def esc(s) -> str:
    return html.escape(str(s or ""), quote=False)


async def tg(method: str, payload: dict) -> dict:
    if not settings.telegram_bot_token:
        sent_log.append({"method": method, **payload})
        return {"ok": False, "description": "TELEGRAM_BOT_TOKEN is not set"}
    async with httpx.AsyncClient(timeout=15) as c:
        r = await c.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}", json=payload)
    try:
        return r.json()
    except ValueError:
        return {"ok": False, "description": f"HTTP {r.status_code}"}


def app_link(href: str = "") -> str:
    return settings.app_url + "/" + (href or "")


async def org_chats(org_id: str) -> list[int]:
    people = await db.all("select telegram_user_id from profiles where org_id = %s and telegram_linked and telegram_user_id is not null", (org_id,))
    org = await db.one("select desk_status, desk_chat_id from orgs where id = %s", (org_id,))
    chats = [p["telegram_user_id"] for p in people]
    if org and org["desk_status"] == "connected" and org["desk_chat_id"]:
        chats.append(org["desk_chat_id"])
    return chats


async def send_to_org(org_id: str, text_html: str, href: str | None = None) -> int:
    sent = 0
    for chat_id in await org_chats(org_id):
        payload = {"chat_id": chat_id, "text": text_html, "parse_mode": "HTML", "disable_web_page_preview": True}
        if href:
            payload["reply_markup"] = {"inline_keyboard": [[{"text": "Open in RokSponsor", "url": app_link(href)}]]}
        if (await tg("sendMessage", payload)).get("ok"):
            sent += 1
    return sent


async def deliver_notifications(limit: int = 50) -> dict:
    rows = await db.all("""select id, org_id, text, href from notifications
                           where not telegram_sent and at > now() - interval '1 day' order by id limit %s""", (limit,))
    sent = 0
    for n in rows:
        try:
            sent += await send_to_org(n["org_id"], esc(n["text"]), n["href"])
        finally:
            await db.run("update notifications set telegram_sent = true where id = %s", (n["id"],))
    return {"notifications": len(rows), "messages": sent}


async def open_talk(me: Me, request_id: str, first_message: str, sponsor: dict) -> dict:
    r = await db.one("""select r.org_id, e.name as event, o.name as org, c.telegram, c.phone from requests r
                        join events e on e.id = r.event_id join orgs o on o.id = r.org_id
                        left join request_contacts c on c.request_id = r.id where r.id = %s""", (request_id,))
    username = re.sub(r"^@", "", r["telegram"] or "")
    if sponsor["desk_status"] == "connected" and sponsor["desk_chat_id"]:
        topic = await tg("createForumTopic", {"chat_id": sponsor["desk_chat_id"], "name": f"{r['event']} · {r['org']}"[:128]})
        thread = topic.get("result", {}).get("message_thread_id") if topic.get("ok") else None
        if thread:
            await db.run("update requests set talk_thread_id = %s where id = %s", (thread, request_id))
        await tg("sendMessage", {"chat_id": sponsor["desk_chat_id"], **({"message_thread_id": thread} if thread else {}), "parse_mode": "HTML",
                                 "disable_web_page_preview": True,
                                 "text": f"<b>{esc(r['event'])}</b> from {esc(r['org'])}\n\n{esc(first_message) or 'You said you are interested.'}\n\n"
                                         f"Organizer: {'@' + esc(username) if username else 'no Telegram given'}{' · ' + esc(r['phone']) if r['phone'] else ''}\n"
                                         f"<a href=\"{app_link('#/inbox/' + request_id)}\">Open the request</a>"})
        person = await db.one("select telegram_user_id from profiles where org_id = %s and telegram_linked and telegram_user_id is not null limit 1", (r["org_id"],))
        if person and first_message:
            await tg("sendMessage", {"chat_id": person["telegram_user_id"], "parse_mode": "HTML",
                                     "text": f"<b>{esc(sponsor['name'])}</b> about {esc(r['event'])}:\n\n{esc(first_message)}"})
        return {"mode": "desk", "groupName": sponsor["desk_group_name"]}
    return {"mode": "link", "url": f"https://t.me/{username}" if username else None}


# ---------- the webhook ----------
async def _use_token(token: str, purpose: str) -> dict | None:
    t = await db.one("""update telegram_link_tokens set used_at = now()
                        where token = %s and purpose = %s and used_at is null and expires_at > now() returning *""", (token, purpose))
    return t


async def _link_person(msg: dict, token: str) -> None:
    chat, frm = msg["chat"]["id"], msg.get("from") or {}
    t = await _use_token(token, "person")
    if not t:
        await tg("sendMessage", {"chat_id": chat, "text": "That link has expired or was already used. Open RokSponsor and press Connect Telegram again."})
        return
    async with db.tx() as c:
        await db.run("update profiles set telegram_user_id = null, telegram_linked = false where telegram_user_id = %s and id <> %s", (frm.get("id"), t["user_id"]), c)
        await db.run("update profiles set telegram_user_id = %s, telegram_linked = true, telegram_username = coalesce(%s, telegram_username) where id = %s",
                     (frm.get("id"), frm.get("username"), t["user_id"]), c)
        if frm.get("username"):
            await db.run("insert into org_contacts (org_id, telegram) values (%s, %s) on conflict (org_id) do update set telegram = excluded.telegram",
                         (t["org_id"], frm["username"]), c)
        name = await db.val("select name from profiles where id = %s", (t["user_id"],), c)
    await tg("sendMessage", {"chat_id": chat, "parse_mode": "HTML",
                             "text": f"You're connected, {esc((name or 'there').split(' ')[0])}. You'll get RokSponsor updates here, and partners can reach you on Telegram.\n\n"
                                     f"<a href=\"{settings.app_url}\">Open RokSponsor</a>"})


async def _link_desk(msg: dict, token: str) -> None:
    chat = msg["chat"]
    t = await _use_token(token, "desk")
    if not t:
        await tg("sendMessage", {"chat_id": chat["id"], "text": "That link has expired. Open RokSponsor → Telegram desk and add the bot again."})
        return
    await db.run("update orgs set desk_status = 'connected', desk_chat_id = %s, desk_group_name = %s, desk_connected_at = now() where id = %s",
                 (chat["id"], chat.get("title") or "Staff group", t["org_id"]))
    forum = chat.get("is_forum")
    await tg("sendMessage", {"chat_id": chat["id"], "text": "This group is now your RokSponsor desk. " + (
        "Each request you say yes to gets its own topic here." if forum else
        "Turn on Topics in the group settings so each request gets its own topic; until then, updates are posted here.")
        + " Make the bot an admin so it can open topics."})


async def _list_requests(msg: dict) -> None:
    p = await db.one("select org_id, role::text as role from profiles where telegram_user_id = %s", ((msg.get("from") or {}).get("id"),))
    if not p:
        await tg("sendMessage", {"chat_id": msg["chat"]["id"], "text": "Connect your account first: open RokSponsor and press Connect Telegram."})
        return
    col = "sponsor_org_id" if p["role"] == "sponsor" else "org_id"
    rows = await db.all(f"""select r.id, r.status::text as status, e.name as event, s.name as sponsor, o.name as organizer from requests r
                            join events e on e.id = r.event_id join orgs s on s.id = r.sponsor_org_id join orgs o on o.id = r.org_id
                            where r.{col} = %s order by r.updated_at desc limit 5""", (p["org_id"],))
    if not rows:
        await tg("sendMessage", {"chat_id": msg["chat"]["id"], "text": "No requests yet."})
        return
    page = "inbox" if p["role"] == "sponsor" else "requests"
    lines = [f"• <b>{esc(r['event'])}</b> · {esc(r['organizer'] if p['role'] == 'sponsor' else r['sponsor'])} · {STATUS.get(r['status'], r['status'])}\n"
             f"  <a href=\"{app_link(f'#/{page}/' + r['id'])}\">Open</a>" for r in rows]
    await tg("sendMessage", {"chat_id": msg["chat"]["id"], "parse_mode": "HTML", "disable_web_page_preview": True, "text": "\n".join(lines)})


async def webhook(update: dict) -> None:
    member = update.get("my_chat_member")
    if member and (member.get("new_chat_member") or {}).get("status") in ("left", "kicked"):
        await db.run("update orgs set desk_status = 'none', desk_chat_id = null, desk_group_name = null, desk_connected_at = null where desk_chat_id = %s",
                     (member["chat"]["id"],))
    msg = update.get("message") or {}
    text = (msg.get("text") or "").strip()
    if not text:
        return
    m = re.match(r"^/start(?:@(\w+))?(?:\s+([A-Za-z0-9_-]{8,64}))?", text)
    if m and (not m.group(1) or m.group(1).lower() == settings.telegram_bot_username.lower()):
        if m.group(2) and msg["chat"]["type"] == "private":
            await _link_person(msg, m.group(2))
        elif m.group(2):
            await _link_desk(msg, m.group(2))
        else:
            await tg("sendMessage", {"chat_id": msg["chat"]["id"], "parse_mode": "HTML",
                                     "text": f"Hi! I'm the RokSponsor bot. To connect, open <a href=\"{settings.app_url}\">RokSponsor</a> and press Connect Telegram."})
    elif text.startswith("/requests"):
        await _list_requests(msg)
    elif msg["chat"]["type"] == "private":
        await tg("sendMessage", {"chat_id": msg["chat"]["id"], "parse_mode": "HTML",
                                 "text": f"I send RokSponsor updates. Type /requests to see your latest ones, or <a href=\"{settings.app_url}\">open the app</a>."})
