"""Email: the one way RokSponsor tells people about their requests outside the app.

Every notification is written to the notifications table first (the in-app bell). The ones that should also go by
email carry an `email` payload; the worker sends those (deliver_notifications) to everyone in the receiving
organization. Sending goes through Resend's HTTP API (RESEND_API_KEY, MAIL_FROM). Without a key nothing is sent
and the notification stays in the app only, so local development and tests never send real email.
"""
from __future__ import annotations

import html
import logging
import re

import httpx

from .. import db
from ..config import settings

log = logging.getLogger("roksponsor.mail")

TG_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")


def clean_telegram(raw) -> str:
    """'@Name', 'name', 't.me/name' or 'https://t.me/name' → 'Name'. Empty stays empty."""
    v = str(raw or "").strip()
    v = re.sub(r"^(https?://)?(www\.)?(t|telegram)\.me/", "", v, flags=re.I)
    return v.split("/")[0].split("?")[0].lstrip("@").strip()


def telegram_problem(v: str) -> str | None:
    """None when v is a usable Telegram username, else what to fix (shown to the person as is)."""
    if not v:
        return "Add your Telegram username."
    if re.fullmatch(r"\+?[\d\s()-]{6,}", v):
        return "That's a phone number. Add your Telegram username, the name that starts with @."
    if not TG_RE.fullmatch(v):
        return "A Telegram username has 5 to 32 English letters, numbers or _, and starts with a letter."
    return None


def app_link(href: str = "") -> str:
    return settings.app_url + "/" + (href or "")


def esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def contact_html(name: str, telegram: str | None, email: str | None) -> str:
    """'Talk to Dara first' block: Telegram and email of the person who acted."""
    bits = []
    if telegram:
        bits.append(f'Telegram <a href="https://t.me/{esc(telegram)}" style="color:#1A6FA0;font-weight:600">@{esc(telegram)}</a>')
    if email:
        bits.append(f'Email <a href="mailto:{esc(email)}" style="color:#0B7A4C;font-weight:600">{esc(email)}</a>')
    if not bits:
        return ""
    return (f'<div style="margin:20px 0 0;padding:16px;border:1px solid #E5ECE8;border-radius:12px">'
            f'<b>Want to talk to {esc(name)} first?</b><br><span style="color:#2E3A35">{" &nbsp;·&nbsp; ".join(bits)}</span></div>')


def build(subject: str, lines: list[str], button: tuple[str, str] | None = None, contact: str = "", note: str | None = None) -> dict:
    """An email payload stored on the notification: subject, plain text and simple HTML."""
    paras = "".join(f'<p style="margin:0 0 12px;font-size:16px;line-height:24px;color:#1F2B26">{esc(x)}</p>' for x in lines if x)
    quote = (f'<p style="margin:0 0 12px;padding:12px 16px;background:#F3F6F4;border-radius:12px;font-size:16px;line-height:24px;color:#2E3A35">'
             f'“{esc(note)}”</p>') if note else ""
    btn = (f'<p style="margin:20px 0 0"><a href="{esc(button[1])}" style="display:inline-block;padding:12px 24px;border-radius:12px;'
           f'background:#0B7A4C;color:#ffffff;font-weight:600;text-decoration:none">{esc(button[0])}</a></p>') if button else ""
    body = (f'<div style="font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px">'
            f'<p style="margin:0 0 20px;font-weight:700;font-size:18px;color:#0B7A4C">RokSponsor</p>{paras}{quote}{btn}{contact}'
            f'<p style="margin:24px 0 0;font-size:13px;line-height:20px;color:#5E6B66">You get this because your organization uses RokSponsor. '
            f'One email per update.</p></div>')
    text = "\n\n".join([*(x for x in lines if x), f"“{note}”" if note else "", f"{button[0]}: {button[1]}" if button else ""]).strip()
    return {"subject": subject[:200], "html": body, "text": text}


async def recipients(org_id: str, c=None) -> list[str]:
    rows = await db.all("""select distinct lower(email) as email from (
                             select email from org_contacts where org_id = %(o)s
                             union all select email from profiles where org_id = %(o)s) x
                           where email is not null and email like '%%@%%'""", {"o": org_id}, c)
    return [r["email"] for r in rows]


async def send(to: list[str], subject: str, html_body: str, text: str, reply_to: str | None = None) -> bool:
    if not to:
        return False
    if not settings.resend_api_key:
        log.info("email not sent (no RESEND_API_KEY): %s → %s", subject, to)
        return False
    payload = {"from": settings.mail_from, "to": to, "subject": subject, "html": html_body, "text": text}
    if reply_to:
        payload["reply_to"] = reply_to
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post("https://api.resend.com/emails", json=payload, headers={"Authorization": f"Bearer {settings.resend_api_key}"})
    if r.status_code >= 300:
        log.warning("email failed %s: %s", r.status_code, r.text[:300])
        return False
    return True


async def deliver_notifications(limit: int = 50) -> dict:
    """Send the email for each notification that has one and hasn't gone yet. Each is tried once: a failure is logged
    and the notification still shows in the app."""
    rows = await db.all("""update notifications set emailed_at = now()
                           where id in (select id from notifications where email is not null and emailed_at is null
                                        order by id limit %s for update skip locked)
                           returning id, org_id, email""", (limit,))
    sent = 0
    for n in rows:
        e = n["email"] or {}
        try:
            ok = await send(await recipients(n["org_id"]), e.get("subject", "RokSponsor"), e.get("html", ""), e.get("text", ""), e.get("replyTo"))
            sent += 1 if ok else 0
        except Exception as ex:  # a bad address or a network blip must not stop the others
            log.warning("email for notification %s failed: %s", n["id"], ex)
    return {"emails": sent, "checked": len(rows)}
