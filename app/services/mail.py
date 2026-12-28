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


FONT = "'Kantumruy Pro', -apple-system, 'Segoe UI', Roboto, Arial, sans-serif"
HEAD = "Gabarito, 'Kantumruy Pro', -apple-system, 'Segoe UI', Roboto, Arial, sans-serif"
LOGO = ('<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round" aria-hidden="true"><path d="M3 11l19-9-9 19-2-8-8-2z"/></svg>')
GAP = '<tr><td height="{h}" style="padding:0;height:{h}px;line-height:{h}px;font-size:1px">&nbsp;</td></tr>'


def contact_html(name: str, telegram: str | None, email: str | None) -> str:
    """'Want to talk to Dara first?' box, shown under the card (design: Mail-request)."""
    bits = []
    if telegram:
        bits.append(f'Telegram <a href="https://t.me/{esc(telegram)}" style="color:#1A6FA0;font-weight:600;text-decoration:underline">@{esc(telegram)}</a>')
    if email:
        bits.append(f'Email <a href="mailto:{esc(email)}" style="color:#0B7A4C;font-weight:600;text-decoration:underline">{esc(email)}</a>')
    if not bits:
        return ""
    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin:0 0 16px"><tr>'
            f'<td bgcolor="#FFFFFF" style="padding:16px;border-radius:12px;background:#FFFFFF;border:1px solid #E5ECE8;font-family:{FONT}">'
            f'<b style="display:block;font-size:16px;line-height:24px;color:#1F2B26">Want to talk to {esc(name)} first?</b>'
            f'<span style="font-size:14px;line-height:20px;color:#2E3A35">{" &nbsp;·&nbsp; ".join(bits)}</span></td></tr></table>')


def person_row(name: str, line: str = "") -> str:
    """The sender row under the logo (design: Mail-changed, Mail-notfit): initials, name, and their role or organization."""
    ini = "".join(w[0] for w in str(name or "?").split()[:2]).upper() or "?"
    return (f'<tr><td style="padding:0"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="44" height="44" align="center" bgcolor="#EEF3F0" style="width:44px;height:44px;border-radius:22px;background:#EEF3F0;font-family:{FONT};font-size:16px;font-weight:600;color:#2E3A35">{esc(ini)}</td>'
            f'<td style="padding:0 0 0 12px;font-family:{FONT}"><b style="display:block;font-size:16px;line-height:24px;color:#1F2B26">{esc(name)}</b>'
            f'<span style="font-size:14px;line-height:20px;color:#5E6B66">{esc(line)}</span></td></tr></table></td></tr>')


def rows_html(title: str, rows: list[tuple[str, str]]) -> str:
    """A small table: a heading, then label | value rows (What changed; who gives what, and by when)."""
    trs = "".join(f'<tr><td valign="top" style="padding:8px 12px 8px 0;border-top:1px solid #EEF3F0;font-family:{FONT};font-size:16px;line-height:24px;color:#1F2B26">{esc(a)}</td>'
                  f'<td valign="top" align="right" style="padding:8px 0;border-top:1px solid #EEF3F0;font-family:{FONT};font-size:14px;line-height:20px;color:#5E6B66">{esc(b)}</td></tr>' for a, b in rows)
    return (f'<tr><td style="padding:0"><b style="display:block;padding:0 0 4px;font-family:{FONT};font-size:16px;line-height:24px;color:#1F2B26">{esc(title)}</b>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{trs}</table></td></tr>')


def build(subject: str, lines: list[str], button: tuple[str, str] | None = None, contact: str = "", note: str | None = None,
          event: dict | None = None, why: str = "You get this because your organization uses RokSponsor. One email per update.",
          person: tuple[str, str] | None = None, tables: list[tuple[str, list[tuple[str, str]]]] | None = None,
          picks: tuple[str, list[tuple[str, str]]] | None = None, after: str = "", pre: str = "") -> dict:
    """An email payload stored on the notification: subject, plain text and HTML in the designed layout (Mail-* boards):
    a white rounded card on a light page with the RokSponsor mark, the message, an optional quote, an optional event
    row ({name, line, pic}), the button; then the contact box and a short footer under the card."""
    lines = [x for x in lines if x]
    pre = esc((pre or (lines[0] if lines else subject))[:140])
    rows = [f'<tr><td style="padding:0"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
            f'<td width="32" height="32" align="center" bgcolor="#0B7A4C" style="width:32px;height:32px;padding:0;border-radius:12px;background:#0B7A4C">{LOGO}</td>'
            f'<td style="padding:0 0 0 8px;font-family:{HEAD};font-size:20px;line-height:28px;font-weight:600;color:#1F2B26">RokSponsor</td></tr></table></td></tr>',
            GAP.format(h=24)]
    if person:
        rows += [person_row(*person), GAP.format(h=16)]
    for i, x in enumerate(lines):
        big = i == 0
        rows.append(f'<tr><td style="padding:0 0 {12 if i < len(lines) - 1 else 0}px;font-family:{HEAD if big else FONT};'
                    f'font-size:{20 if big else 16}px;line-height:{28 if big else 24}px;font-weight:{600 if big else 400};color:{"#1F2B26" if big else "#2E3A35"}">{esc(x)}</td></tr>')
    if note:
        rows += [GAP.format(h=16), f'<tr><td bgcolor="#F3F6F4" style="padding:12px 16px;border-radius:12px;background:#F3F6F4;font-family:{FONT};'
                                   f'font-size:16px;line-height:24px;color:#2E3A35">“{esc(note)}”</td></tr>']
    if event and event.get("name"):
        pic = event.get("pic") or ""
        pic = pic if pic.startswith("http") else (app_link(pic) if pic and not pic.startswith("data:") else "")
        img = (f'<td width="96" valign="top" style="padding:0 16px 0 0"><img src="{esc(pic)}" width="96" height="64" alt="" '
               f'style="display:block;width:96px;height:64px;border-radius:12px;object-fit:cover"></td>') if pic else ""
        rows += [GAP.format(h=24), '<tr><td style="padding:0;border-top:1px solid #EEF3F0;height:1px;line-height:1px;font-size:1px"></td></tr>', GAP.format(h=24),
                 f'<tr><td style="padding:0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{img}'
                 f'<td valign="middle" style="padding:0;font-family:{FONT};font-size:16px;line-height:24px;color:#2E3A35">'
                 f'<b style="display:block;color:#1F2B26">{esc(event["name"])}</b>{esc(event.get("line", ""))}</td></tr></table></td></tr>']
    for t, rr in tables or []:
        if rr:
            rows += [GAP.format(h=24), rows_html(t, rr)]
    if picks and picks[1]:
        cards = "".join(f'<tr><td style="padding:12px 0;border-top:1px solid #EEF3F0;font-family:{FONT};font-size:16px;line-height:24px;color:#2E3A35">'
                        f'<b style="display:block;color:#1F2B26">{esc(a)}</b>{esc(b)}</td></tr>' for a, b in picks[1])
        rows += [GAP.format(h=24), f'<tr><td style="padding:0"><b style="display:block;font-family:{FONT};font-size:16px;line-height:24px;color:#1F2B26">{esc(picks[0])}</b>'
                                   f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{cards}</table></td></tr>']
    if button:
        rows += [GAP.format(h=24), f'<tr><td style="padding:0"><table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
                                   f'<td bgcolor="#0B7A4C" style="border-radius:12px;background:#0B7A4C"><a href="{esc(button[1])}" '
                                   f'style="display:inline-block;padding:12px 24px;font-family:{FONT};font-size:16px;line-height:24px;font-weight:600;'
                                   f'color:#FFFFFF;text-decoration:none;border-radius:12px">{esc(button[0])}</a></td></tr></table></td></tr>']
    if after:
        rows += [GAP.format(h=16), f'<tr><td style="padding:0;font-family:{FONT};font-size:14px;line-height:20px;color:#5E6B66">{esc(after)}</td></tr>']
    card = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="border-collapse:separate"><tr>'
            '<td bgcolor="#FFFFFF" style="padding:24px;border-radius:24px;background:#FFFFFF">'
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">' + "".join(rows) + '</table></td></tr></table>')
    foot = (f'<p style="margin:0;font-family:{FONT};font-size:14px;line-height:20px;color:#5E6B66">{esc(why)}<br>'
            f'<a href="{esc(app_link("#/"))}" style="color:#0B7A4C;font-weight:600;text-decoration:underline">Open RokSponsor</a></p>')
    body = (f'<!doctype html><html><body style="margin:0;padding:0;background:#F3F6F4">'
            f'<div style="display:none;max-height:0;overflow:hidden">{pre}</div>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F3F6F4" style="background:#F3F6F4"><tr><td align="center" style="padding:24px 16px 32px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:568px"><tr><td style="padding:0 0 16px">{card}</td></tr>'
            f'<tr><td style="padding:0 12px">{contact}{foot}</td></tr></table></td></tr></table></body></html>')
    text = "\n\n".join([f"{person[0]} · {person[1]}" if person else "", *lines, f"“{note}”" if note else "",
                          *("\n".join([t, *(f"{a}: {b}" for a, b in rr)]) for t, rr in (tables or []) if rr),
                          "\n".join([picks[0], *(f"{a}: {b}" for a, b in picks[1])]) if picks and picks[1] else "",
                          f"{event['name']} · {event.get('line', '')}" if event and event.get("name") else "",
                          f"{button[0]}: {button[1]}" if button else "", after]).strip()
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
            ok = await send(e.get("to") or await recipients(n["org_id"]), e.get("subject", "RokSponsor"), e.get("html", ""), e.get("text", ""), e.get("replyTo"))
            sent += 1 if ok else 0
        except Exception as ex:  # a bad address or a network blip must not stop the others
            log.warning("email for notification %s failed: %s", n["id"], ex)
    return {"emails": sent, "checked": len(rows)}
