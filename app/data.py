"""What the AI reads: rows an org may see (the same rules as the app), and files from the org's own folder.

Rows are turned into the same shapes the frontend uses (public/js/api/supabase.js), so the rules in rules.py read
events, listings and requests exactly as public/js/lib/fit.js does.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol
from urllib.parse import quote

import pathlib

import httpx
from fastapi import HTTPException

from . import db
from .config import settings


# ---------- row → frontend shape ----------
def ts(v: Any) -> int | None:
    if not v:
        return None
    try:
        return int(datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def org_from_row(o: dict | None) -> dict:
    o = o or {}
    pub = o.get("contact_public") or {}
    return {"id": o.get("id"), "kind": o.get("kind"), "name": o.get("name", ""), "short": o.get("short") or o.get("name", ""),
            "kindLabel": o.get("kind_label") or "", "city": o.get("city") or "", "delivered": o.get("delivered") or 0,
            "replyDays": o.get("reply_days"), "contact": {"name": pub.get("name", ""), "role": pub.get("role", "")}}


def event_from_row(e: dict) -> dict:
    return {"id": e["id"], "orgId": e.get("org_id"), "name": e.get("name", ""), "type": e.get("type") or "", "description": e.get("description") or "",
            "city": e.get("city") or "", "venue": e.get("venue") or "", "dateKind": e.get("date_kind") or "one",
            "start": e.get("start_date") or "", "end": e.get("end_date") or "", "guests": e.get("guests"), "guestsLast": e.get("guests_last"),
            "audience": e.get("audience") or "", "age": e.get("age") or "", "needs": e.get("needs") or [], "offers": e.get("offers") or [],
            "tiers": e.get("tiers") or [], "taken": e.get("taken") or {}, "packageNote": e.get("package_note") or "", "proposal": e.get("proposal"), "listed": e.get("listed", True), "past": e.get("past", False), "org": org_from_row(e.get("org"))}


def listing_from_row(l: dict) -> dict:
    return {"id": l["id"], "orgId": l.get("org_id"), "title": l.get("title") or "", "about": l.get("about") or "", "objective": l.get("objective") or "",
            "published": l.get("published", False), "gives": l.get("gives") or [], "wants": l.get("wants") or [],
            "requirements": l.get("requirements") or [], "criteria": l.get("criteria") or [], "tiers": l.get("tiers") or [],
            "updatedAt": ts(l.get("updated_at")), "org": org_from_row(l.get("org"))}


def request_from_row(r: dict) -> dict:
    return {"id": r["id"], "status": r.get("status"), "eventId": r.get("event_id"), "listingId": r.get("listing_id"),
            "orgId": r.get("org_id"), "sponsorOrgId": r.get("sponsor_org_id"), "tiers": r.get("tiers") or [],
            "items": r.get("items") or [], "returns": r.get("returns") or [], "answers": r.get("answers") or {},
            "note": r.get("note") or "", "event": event_from_row(r["event"]) if r.get("event") else None,
            "listing": listing_from_row(r["listing"]) if r.get("listing") else None,
            "organizer": org_from_row(r.get("organizer")), "sponsor": org_from_row(r.get("sponsor"))}


class Data(Protocol):
    async def my_org(self) -> str: ...
    async def get_event(self, event_id: str) -> dict: ...
    async def get_listing(self, listing_id: str) -> dict: ...
    async def published_listings(self) -> list[dict]: ...
    async def open_events(self) -> list[dict]: ...
    async def get_request(self, request_id: str) -> dict: ...
    async def download(self, path: str) -> bytes: ...


EV = "to_jsonb(e) || jsonb_build_object('org', to_jsonb(o), 'taken', {taken}) as row from events e join orgs o on o.id = e.org_id"
LS = "to_jsonb(l) || jsonb_build_object('org', to_jsonb(o)) as row from listings l join orgs o on o.id = l.org_id"


def _ev() -> str:
    from .services.catalog import TAKEN
    return EV.replace("{taken}", TAKEN)


class DbData:
    """What the AI may read on behalf of one organization: the same visibility rules as the app (services/catalog.py)."""

    def __init__(self, org_id: str):
        self.org_id = org_id

    async def my_org(self) -> str:
        return self.org_id

    async def get_event(self, event_id: str) -> dict:
        from .services.catalog import EVENT_SEEN
        r = await db.one(f"select {_ev()} where e.id = %(id)s and {EVENT_SEEN}", {"id": event_id, "v": self.org_id})
        if not r:
            raise HTTPException(404, "That event wasn't found, or it isn't yours to see.")
        return event_from_row(r["row"])

    async def get_listing(self, listing_id: str) -> dict:
        from .services.catalog import LISTING_SEEN
        r = await db.one(f"select {LS} where l.id = %(id)s and {LISTING_SEEN}", {"id": listing_id, "v": self.org_id})
        if not r:
            raise HTTPException(404, "That listing wasn't found, or it isn't yours to see.")
        return listing_from_row(r["row"])

    async def published_listings(self) -> list[dict]:
        return [listing_from_row(r["row"]) for r in await db.all(f"select {LS} where l.published")]

    async def open_events(self) -> list[dict]:
        return [event_from_row(r["row"]) for r in await db.all(
            f"select {_ev()} where e.deleted_at is null and e.listed and not e.past and (e.start_date is null or e.start_date >= current_date)")]

    async def get_request(self, request_id: str) -> dict:
        r = await db.one("""select to_jsonb(r) || jsonb_build_object(
                               'event', to_jsonb(e), 'listing', to_jsonb(l) || jsonb_build_object('org', to_jsonb(so)),
                               'organizer', to_jsonb(oo), 'sponsor', to_jsonb(so)) as row
                            from requests r join events e on e.id = r.event_id join listings l on l.id = r.listing_id
                            join orgs oo on oo.id = r.org_id join orgs so on so.id = r.sponsor_org_id
                            where r.id = %(id)s and (r.org_id = %(v)s or r.sponsor_org_id = %(v)s)""", {"id": request_id, "v": self.org_id})
        if not r:
            raise HTTPException(404, "That request wasn't found, or it isn't yours to see.")
        return request_from_row(r["row"])

    async def download(self, path: str) -> bytes:
        return await download(self.org_id, path)


def _clean_path(org_id: str, path: str) -> str:
    path = str(path or "").lstrip("/")
    if path.startswith(settings.storage_bucket + "/"):
        path = path[len(settings.storage_bucket) + 1:]
    if not path.startswith(f"{org_id}/") or ".." in path or "\\" in path:
        raise HTTPException(403, "You can only use files from your own organization.")
    return path


def service_headers() -> dict:
    """The new secret keys (sb_secret_…) go in the apikey header only; the legacy service_role JWT also as a Bearer token."""
    k = settings.supabase_service_role_key
    return {"apikey": k} if k.startswith("sb_") else {"apikey": k, "Authorization": f"Bearer {k}"}


async def download(org_id: str, path: str) -> bytes:
    """A file from the org's own folder: Supabase Storage (service role, after the folder check) or, in local
    development, the FILES_DIR folder."""
    path = _clean_path(org_id, path)
    if settings.dev_auth and not settings.supabase_service_role_key:
        f = pathlib.Path(settings.files_dir) / path
        if not f.is_file():
            raise HTTPException(404, "That file wasn't found. Upload it again.")
        return f.read_bytes()
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.get(f"{settings.supabase_url}/storage/v1/object/{settings.storage_bucket}/{path}",
                        headers=service_headers())
    if r.status_code in (400, 404):
        raise HTTPException(404, "That file wasn't found. Upload it again.")
    if r.status_code >= 400:
        raise HTTPException(502, f"Couldn't fetch the file ({r.status_code}).")
    if len(r.content) > settings.max_file_mb * 1_000_000:
        raise HTTPException(413, f"The file is over {settings.max_file_mb} MB.")
    return r.content


async def open_link(org_id: str, path: str) -> str:
    """A link that opens one file from the org's folder for 10 minutes. Whoever calls this has checked that the person may
    see the file; the folder check here stops a saved path from pointing at another organization's files."""
    path = quote(_clean_path(org_id, path))
    if settings.dev_auth and not settings.supabase_service_role_key:
        return f"/api/v1/files/{path}"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(f"{settings.supabase_url}/storage/v1/object/sign/{settings.storage_bucket}/{path}",
                         headers=service_headers(), json={"expiresIn": 600})
    if r.status_code in (400, 404):
        raise HTTPException(404, "That file isn't there any more. Ask the organizer for it.")
    if r.status_code >= 400:
        raise HTTPException(502, "Couldn't open the file. Try again in a minute.")
    return f"{settings.supabase_url}/storage/v1{r.json()['signedURL']}"


def save_local(org_id: str, path: str, content: bytes) -> str:
    """Local development: keep an uploaded file on disk (live sites upload straight to Supabase Storage)."""
    path = _clean_path(org_id, path)
    f = pathlib.Path(settings.files_dir) / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(content)
    return path
