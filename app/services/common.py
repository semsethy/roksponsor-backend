"""Small pieces every service uses: plain errors, notifications (the outbox) and the activity log."""
from __future__ import annotations

from typing import NoReturn

from fastapi import HTTPException
from psycopg import AsyncConnection

from .. import db, jobs
from ..auth import Me


def fail(message: str, status: int = 400) -> NoReturn:
    """A message the person can act on. The frontend shows it as is."""
    raise HTTPException(status, message)


def need(me: Me, role: str | None = None) -> Me:
    if role and me.role != role:
        fail("This page is for " + ("sponsors" if role == "sponsor" else "organizers") + ".", 403)
    return me


async def setting(key: str, c: AsyncConnection | None = None):
    return await db.val("select value from settings where key = %s", (key,), c)


async def notify(org_id: str, text: str, href: str | None, c: AsyncConnection | None = None, email: dict | None = None) -> None:
    """In-app notification. With `email` (services/mail.build) it's also the outbox: the worker emails everyone in the
    organization (deliver_notifications)."""
    await db.run("insert into notifications (org_id, text, href, email) values (%s, %s, %s, %s)",
                 (org_id, text, href, db.J(email) if email else None), c)
    if email:
        await jobs.enqueue("deliver_notifications", {}, dedupe_key="deliver_notifications", c=c)


async def activity(kind: str, *, org_id: str | None = None, user_id: str | None = None, ref_id: str | None = None,
                   data: dict | None = None, c: AsyncConnection | None = None) -> None:
    """Everything that happened, for learning which pitches, tiers and prices get agreed."""
    await db.run("insert into activity (kind, org_id, user_id, ref_id, data) values (%s, %s, %s, %s, %s)",
                 (kind, org_id, user_id, ref_id, db.J(data or {})), c)
