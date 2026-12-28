"""RokSponsor backend: FastAPI. The one place for business rules, AI, email and background work.

    browser ──► Vercel (static frontend; /api/* is forwarded here) ──► FastAPI
                                                                       ├─ services/   business rules (requests, credits, plans…)
                                                                       ├─ graphs/     LangGraph steps for AI features
                                                                       ├─ agents/     matching, screening, follow-ups (run by the worker)
                                                                       ├─ ai/gateway  every model call: routing, typed output, logging
                                                                       └─ Postgres (Supabase): data · Supabase Auth: sign-in · Storage: files

Every route under /v1 needs a signed-in user (Authorization: Bearer <token>), except /v1/demo-accounts and the
local-only /v1/auth/dev-sign-in. Errors are {"error": "plain message"}.
"""
from __future__ import annotations

import asyncio
import logging
import mimetypes
import time
from contextlib import asynccontextmanager

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db, worker
from .agents import followup, screening
from .ai import gateway
from .auth import Me, User, current_me, current_user, me_for, optional_me
from .config import settings
from .data import DbData, download, save_local
from .graphs import listing, match, proposal, request as req
from .schemas import (EventBody, FileBody, ListingBody, NoteBody, ObjectiveBody, PairBody, PolicyBody, ReportBody, RequestBody, TextBody)
from .services import accounts, catalog, money, offers, payments, requests
from .services.common import fail

STARTED = time.monotonic()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("roksponsor.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Serverless (Vercel): connect on the first request that needs the database, and never close the pool on shutdown,
    # because the platform may shut one part down while another request is still using it.
    # Always-on server (WORKER_IN_API=true, Render/Docker): connect at start, run the worker, close cleanly at the end.
    stop, task = asyncio.Event(), None
    if settings.database_url and settings.worker_in_api:
        try:  # a wrong DATABASE_URL must not stop the app from starting: /health then says database: false
            await db.open_pool()
        except Exception as e:
            log.error("couldn't connect to the database: %s", e)
        task = asyncio.create_task(worker.loop(stop))
    yield
    if task:
        stop.set()
        await task
        await db.close_pool()


app = FastAPI(title="RokSponsor backend", version="4.0.0", lifespan=lifespan,
              description="Business rules, AI (LangGraph + LangChain), agents and email. AI drafts; code checks; people decide.")
app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type"], max_age=3600)


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, e: StarletteHTTPException):
    return JSONResponse(status_code=e.status_code, content={"error": "No such address on the RokSponsor backend. Try /health." if e.status_code == 404 and e.detail == "Not Found" else e.detail})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, e: Exception):
    """Anything unexpected: log it, and answer in the app's usual shape with a hint where there is one."""
    import psycopg
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    if isinstance(e, psycopg.errors.UndefinedTable):
        return JSONResponse(status_code=500, content={"error": "The database has no RokSponsor tables yet. Run database/schema.sql in Supabase → SQL Editor, then try again."})
    if isinstance(e, psycopg.errors.UndefinedColumn):
        return JSONResponse(status_code=500, content={"error": "The database tables are from an older version. Run database/schema.sql again in Supabase → SQL Editor (it keeps your data)."})
    if isinstance(e, psycopg.OperationalError):
        return JSONResponse(status_code=503, content={"error": "RokSponsor can't reach its database right now. Try again in a moment."})
    return JSONResponse(status_code=500, content={"error": "Something went wrong on our side. Try again; if it keeps happening, tell us what you were doing."})


class StripApiPrefix:
    """The website forwards /api/x to the backend as /x. If a request still arrives as /api/x (someone opens the
    backend's own address with /api, or the forward is set up with /api), it's treated the same."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                new = path[4:] or "/"
                scope = {**scope, "path": new, "raw_path": new.encode()}
        await self.inner(scope, receive, send)


app.add_middleware(StripApiPrefix)


@app.middleware("http")
async def tag_ai_calls(request: Request, call_next):
    t0 = time.monotonic()
    resp = await call_next(request)
    if request.url.path.startswith("/v1/") and time.monotonic() - t0 > 3:
        log.info("%s %s took %.1fs", request.method, request.url.path, time.monotonic() - t0)
    return resp


def data_for(me: Me = Depends(current_me)) -> DbData:
    """What the AI may read for this person (overridden in tests with in-memory data)."""
    return DbData(me.org_id)


def tagged(me: Me):
    return gateway.context(org_id=me.org_id, user_id=me.user_id)


# ---------- public ----------
@app.get("/")
async def root():
    return {"service": "RokSponsor backend", "ok": True, "try": ["/health", "/config"],
            "note": "The website calls this backend through its own /api/... address."}


@app.get("/health")
async def health():
    reused = db.pool is not None and not db.pool.closed     # was a connection already open from an earlier request?
    ok, why, target = False, "DATABASE_URL is not set", None
    if settings.database_url:
        target = db.describe_url(settings.database_url)
        try:
            ok, why = await db.val("select true"), ""
            if not await db.val("select to_regclass('public.jobs') is not null and to_regclass('public.requests') is not null"):
                ok, why = False, "Connected, but the RokSponsor tables aren't there yet. Run database/schema.sql in Supabase → SQL Editor."
        except Exception as e:
            ok, why = False, await db.diagnose(settings.database_url) or f"{type(e).__name__}: {str(e)[:200]}"
    speed = {}
    if ok:
        import os
        t0 = time.monotonic(); await db.val("select 1"); first = (time.monotonic() - t0) * 1000
        t0 = time.monotonic(); await db.val("select 1"); second = (time.monotonic() - t0) * 1000
        speed = {"speed": {"backend_region": os.getenv("VERCEL_REGION", "not on Vercel"), "database_host": (db.describe_url(settings.database_url).split("@")[-1]),
                           "query_ms": round(second), "first_query_ms": round(first), "connection_reused": reused,
                           "backend_warm_for_s": round(time.monotonic() - STARTED)}}
    return {"ok": bool(ok), "database": bool(ok), **speed, **({"database_error": why, "database_target": target} if why else {}), "models": {"smart": settings.model_smart, "fast": settings.model_fast},
            "gemini": bool(settings.gemini_api_key), "email": bool(settings.resend_api_key), "worker_in_api": settings.worker_in_api}


@app.get("/config")
async def config():
    """Public values the browser needs. Never a secret."""
    return {"supabaseUrl": settings.supabase_url, "supabaseAnonKey": settings.supabase_anon_key, "devAuth": settings.dev_auth,
            "demoBanner": settings.demo_banner, "api": "/api"}


@app.get("/v1/demo-accounts")
async def demo_accounts():
    return await accounts.demo_accounts()


@app.post("/v1/auth/dev-sign-in")
async def dev_sign_in(body: dict = Body(...)):
    return await accounts.dev_sign_in(body.get("email", ""), body.get("password", ""))


# ---------- background jobs without an always-on worker (Vercel) ----------
@app.post("/v1/jobs/tick")
async def jobs_tick(me: Me = Depends(current_me)):
    """The open app pings this every 30 s and after actions that queue work. It runs due jobs for a few seconds.
    Any signed-in person may trigger it; the jobs themselves run as the system, not as that person."""
    return await worker.run_for(settings.tick_seconds)


@app.get("/cron/tick")
async def cron_tick(request: Request):
    """Vercel Cron (and any outside scheduler such as cron-job.org) calls this with Authorization: Bearer CRON_SECRET."""
    if not settings.cron_secret or request.headers.get("authorization") != f"Bearer {settings.cron_secret}":
        raise HTTPException(401, "Bad secret")
    return await worker.run_for(settings.tick_seconds * 2)


# ---------- me, org, notifications ----------
@app.get("/v1/me")
async def get_me(user: User = Depends(current_user)):
    """The session. Someone signed in (e.g. with Google) who hasn't chosen organizer or sponsor yet gets
    needsOnboarding, and the app shows the "Finish setting up" step."""
    if not await db.val("select 1 from profiles where id = %s", (user.id,)):
        return {"profile": None, "org": None, "needsOnboarding": True, "email": user.email, "name": user.name}
    return await accounts.session(await me_for(user))


@app.post("/v1/onboarding")
async def onboarding(body: dict = Body(...), user: User = Depends(current_user)):
    return await accounts.complete_signup(user, body)


@app.patch("/v1/me")
async def patch_me(body: dict = Body(...), me: Me = Depends(current_me)):
    return await accounts.update_profile(me, body)


@app.post("/v1/org/team")
async def team_invite(body: dict = Body(...), me: Me = Depends(current_me)):
    return await accounts.team_invite(me, body.get("email", ""), body.get("role", ""))


@app.patch("/v1/org/team")
async def team_change(body: dict = Body(...), me: Me = Depends(current_me)):
    return await accounts.team_change(me, body.get("email", ""), body.get("role"), bool(body.get("remove")))


@app.patch("/v1/org")
async def patch_org(body: dict = Body(...), me: Me = Depends(current_me)):
    return await accounts.update_org(me, body)


@app.get("/v1/orgs/{org_id}")
async def get_org(org_id: str, me: Me = Depends(current_me)):
    return await accounts.get_org(me, org_id)


@app.get("/v1/notifications")
async def notifications(me: Me = Depends(current_me)):
    return await accounts.notifications(me)


@app.post("/v1/notifications/read")
async def notifications_read(me: Me = Depends(current_me)):
    await accounts.mark_read(me)
    return {"ok": True}


@app.get("/v1/changes")
async def changes(me: Me = Depends(current_me)):
    return await accounts.changes(me)


@app.post("/v1/files")
async def upload_dev(file: UploadFile = File(...), kind: str = Form("files"), me: Me = Depends(current_me)):
    """Local development only: live sites upload straight to the org's folder in Supabase Storage."""
    if not settings.dev_auth or settings.supabase_service_role_key:
        fail("Upload files to Supabase Storage.", 404)
    content = await file.read()
    if len(content) > settings.max_file_mb * 1_000_000:
        fail(f"The file is over {settings.max_file_mb} MB.", 413)
    safe = "".join(ch if ch.isalnum() or ch in ".-_" else "-" for ch in (file.filename or "file"))[-80:]
    path = save_local(me.org_id, f"{me.org_id}/{kind.strip('/') or 'files'}/{int(time.time() * 1000)}-{safe}", content)
    return {"path": path, "name": file.filename, "size": len(content)}


@app.get("/v1/files/{path:path}")
async def open_dev(path: str):
    """Local development only: opens a file kept on this computer (live sites use a Supabase Storage link)."""
    if not settings.dev_auth or settings.supabase_service_role_key:
        fail("That file wasn't found.", 404)
    return Response(await download(path.split("/")[0], path), media_type=mimetypes.guess_type(path)[0] or "application/octet-stream")


# ---------- events and listings ----------
@app.get("/v1/events/mine")
async def my_events(me: Me = Depends(current_me)):
    return await catalog.my_events(me)


@app.get("/v1/events/open")
async def open_events(me: Me | None = Depends(optional_me)):
    """Public too: the home page shows open events before anyone signs in (no contact details)."""
    return await catalog.open_events(me)


@app.get("/v1/events/{event_id}")
async def get_event(event_id: str, me: Me | None = Depends(optional_me)):
    """Public for open events: someone not signed in gets the first parts only (catalog.visitor_event)."""
    ev = await catalog.get_event(me, event_id)
    if ev is None and me is None:
        raise HTTPException(404, "That event wasn't found.")
    return ev


@app.get("/v1/events/{event_id}/proposal")
async def open_proposal(event_id: str, me: Me = Depends(current_me)):
    """A link to the proposal file that works for 10 minutes: the owner and sponsors they asked."""
    return await catalog.proposal_link(me, event_id)


@app.post("/v1/events")
async def save_event(body: dict = Body(...), me: Me = Depends(current_me)):
    return await catalog.save_event(me, body)


@app.delete("/v1/events/{event_id}")
async def delete_event(event_id: str, me: Me = Depends(current_me)):
    return await catalog.delete_event(me, event_id)


@app.get("/v1/listings")
async def listings(me: Me | None = Depends(optional_me)):
    """Public too: published listings are what the home page and Find sponsors show."""
    return await catalog.published_listings(me)


@app.get("/v1/listings/mine")
async def my_listing(me: Me = Depends(current_me)):
    return await catalog.my_listing(me)


@app.put("/v1/listings/mine")
async def save_listing(body: dict = Body(...), me: Me = Depends(current_me)):
    return await catalog.save_listing(me, body.get("listing") or {}, body.get("publish"))


@app.get("/v1/listings/{listing_id}")
async def get_listing(listing_id: str, me: Me | None = Depends(optional_me)):
    """Public for published listings: someone not signed in gets the first parts only (catalog.visitor_listing)."""
    l = await catalog.get_listing(me, listing_id)
    if l is None and me is None:
        raise HTTPException(404, "That listing wasn't found.")
    return l


# ---------- requests ----------
@app.get("/v1/requests")
async def my_requests(me: Me = Depends(current_me)):
    return await requests.my_requests(me)


@app.get("/v1/requests/find")
async def find_request(event: str, listing: str, me: Me = Depends(current_me)):
    return await requests.find_for(me, event, listing)


@app.get("/v1/requests/{request_id}")
async def get_request(request_id: str, me: Me = Depends(current_me)):
    return await requests.get_request(me, request_id)


@app.post("/v1/requests")
async def send_request(body: dict = Body(...), me: Me = Depends(current_me)):
    return await requests.send(me, body.get("eventId"), body.get("listingId"))


@app.post("/v1/requests/{request_id}/{action}")
async def request_action(request_id: str, action: str, body: dict = Body(default={}), me: Me = Depends(current_me)):
    if action == "open":
        return await requests.mark_opened(me, request_id)
    if action == "talk":
        return await requests.start_talk(me, request_id, body.get("firstMessage", ""))
    if action == "agree":                       # one side marks it agreed, picking a tier (kept for older clients)
        return await requests.agree(me, request_id, body.get("tierId"))
    if action == "yes":                         # the design's loop: agreed when both said yes to the same offer
        return await offers.say_yes(me, request_id)
    if action == "offer":
        return await offers.send_offer(me, request_id, body)
    if action == "telegram":
        return await offers.send_offer(me, request_id, body, source="telegram")
    if action == "event-changed":
        return await offers.event_changed(me, request_id, body.get("kind", ""), body.get("start"), body.get("words", ""))
    if action == "new-date":
        return await offers.new_date_answer(me, request_id, bool(body.get("ok")))
    if action == "stop":
        return await offers.stop(me, request_id, body.get("words", ""))
    if action == "confirm-report":
        return await offers.confirm_report(me, request_id)
    if action == "report-more":
        return await offers.ask_more(me, request_id, body.get("text", ""))
    if action == "report-again":
        return await offers.update_report(me, request_id, body.get("report") or {})
    if action == "undo-agree":
        return await requests.undo_agree(me, request_id)
    if action == "report":
        return await requests.report(me, request_id, body.get("report") or {})
    if action == "decline":
        return await requests.decline(me, request_id, body.get("text", ""))
    if action == "reopen":                      # the sponsor takes back "Not a fit"
        return await requests.reopen(me, request_id)
    if action == "withdraw":
        return await requests.withdraw(me, request_id)
    fail("Unknown action.", 404)


@app.get("/v1/drafts")
async def drafts(me: Me = Depends(current_me)):
    return await requests.my_drafts(me)


@app.get("/v1/drafts/{event_id}/{listing_id}")
async def get_draft(event_id: str, listing_id: str, me: Me = Depends(current_me)):
    return await requests.get_draft(me, event_id, listing_id)


@app.put("/v1/drafts/{event_id}/{listing_id}")
async def save_draft(event_id: str, listing_id: str, body: dict = Body(...), me: Me = Depends(current_me)):
    return await requests.save_draft(me, event_id, listing_id, body.get("draft") or {})


@app.delete("/v1/drafts/{event_id}/{listing_id}")
async def delete_draft(event_id: str, listing_id: str, me: Me = Depends(current_me)):
    await requests.delete_draft(me, event_id, listing_id)
    return {"ok": True}


@app.post("/v1/invites")
async def invite(body: dict = Body(...), me: Me = Depends(current_me)):
    await requests.invite(me, body.get("eventId"))
    return {"ok": True}


@app.delete("/v1/invites/{event_id}")
async def uninvite(event_id: str, me: Me = Depends(current_me)):
    await requests.uninvite(me, event_id)
    return {"ok": True}


@app.post("/v1/invites/{invite_id}/answer")
async def answer_invite(invite_id: str, body: dict = Body(...), me: Me = Depends(current_me)):
    await requests.answer_invite(me, invite_id, bool(body.get("no", True)))
    return {"ok": True}


@app.get("/v1/invites")
async def invites(me: Me = Depends(current_me)):
    return await requests.my_invites(me)


# ---------- credits, plans, budget ----------
@app.get("/v1/wallet")
async def wallet(me: Me = Depends(current_me)):
    return await money.wallet(me)


@app.post("/v1/wallet/buy")
async def buy(body: dict = Body(...), me: Me = Depends(current_me)):
    return await money.buy_pack(me, body.get("packId", ""))


@app.get("/v1/payments/price")
async def payment_price(n: int):
    return {"n": n, "price": payments.price_for(n)}


@app.post("/v1/payments")
async def payment_new(body: dict = Body(...), me: Me = Depends(current_me)):
    return await payments.create(me, body)


@app.get("/v1/payments/{payment_id}")
async def payment_get(payment_id: str, me: Me = Depends(current_me)):
    return await payments.get(me, payment_id)


@app.post("/v1/payments/{payment_id}/test")
async def payment_test(payment_id: str, body: dict = Body(...), me: Me = Depends(current_me)):
    """TEST MODE: stands in for the bank until a KHQR/card provider is connected."""
    return await payments.test_result(me, payment_id, bool(body.get("ok")))


@app.post("/v1/payments/webhook")
async def payment_webhook(request: Request):
    raw = await request.body()
    if not payments.webhook_ok(request.headers.get("x-signature", ""), raw):
        raise HTTPException(401, "Bad signature")
    data = await request.json()
    return await payments.settle(str(data.get("paymentId")), data.get("status") == "paid", data.get("ref"))


@app.get("/v1/billing")
async def billing(me: Me = Depends(current_me)):
    return await money.billing(me)


@app.post("/v1/billing/plan")
async def plan(body: dict = Body(...), me: Me = Depends(current_me)):
    return await money.schedule_plan(me, body.get("planId", ""))


@app.get("/v1/budget")
async def budget(me: Me = Depends(current_me)):
    return await money.budget(me)


@app.put("/v1/budget")
async def set_budget(body: dict = Body(...), me: Me = Depends(current_me)):
    return await money.set_budget(me, body)


# ---------- agents: suggestions and approvals ----------
@app.get("/v1/suggestions")
async def suggestions(me: Me = Depends(current_me)):
    return await db.all("""select s.id, s.kind, s.event_id, s.listing_id, s.score, s.band, s.similarity, s.reasons, s.status, s.created_at,
                                  to_jsonb(e) as event, to_jsonb(l) || jsonb_build_object('org', org_view(l.org_id, %(v)s)) as listing,
                                  org_view(e.org_id, %(v)s) as organizer
                           from suggestions s join events e on e.id = s.event_id join listings l on l.id = s.listing_id
                           where s.org_id = %(v)s and s.status in ('new', 'seen') and l.published and e.listed and not e.past and e.deleted_at is null
                             and (e.start_date is null or e.start_date >= current_date)
                             and not exists (select 1 from requests r where r.event_id = s.event_id and r.listing_id = s.listing_id and r.status <> 'withdrawn')
                           order by s.status, s.score desc, s.created_at desc limit 30""", {"v": me.org_id})


@app.post("/v1/suggestions/{sid}")
async def suggestion_status(sid: str, body: dict = Body(...), me: Me = Depends(current_me)):
    status = body.get("status")
    if status not in ("seen", "dismissed", "acted"):
        fail("Unknown status.")
    await db.run("update suggestions set status = %s, updated_at = now() where id = %s and org_id = %s", (status, sid, me.org_id))
    from .services.common import activity
    await activity(f"suggestion_{status}", org_id=me.org_id, user_id=me.user_id, ref_id=sid)
    return {"ok": True}


@app.get("/v1/approvals")
async def approvals(me: Me = Depends(current_me)):
    return await followup.pending(me)


@app.post("/v1/approvals/{aid}/approve")
async def approve(aid: str, body: dict = Body(default={}), me: Me = Depends(current_me)):
    return await followup.approve(me, aid, body.get("text"))


@app.post("/v1/approvals/{aid}/dismiss")
async def dismiss(aid: str, me: Me = Depends(current_me)):
    return await followup.dismiss(me, aid)


# ---------- AI: organizer ----------
@app.post("/v1/proposals/process")
async def process_proposal(body: FileBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await proposal.process_proposal(data, body.file_path)


@app.post("/v1/events/read-packages")
async def read_packages(body: FileBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await proposal.read_packages(data, body.file_path)


@app.post("/v1/events/describe")
async def describe_event(body: TextBody, me: Me = Depends(current_me)):
    with tagged(me):
        return await proposal.describe_event(body.text)


@app.post("/v1/events/rewrite-description")
async def rewrite_description(body: TextBody, me: Me = Depends(current_me)):
    if not body.text.strip():
        return {"text": ""}
    with tagged(me):
        return await req.draft_text(req.rewrite_loader(body.text[:3000]), max_len=900)


@app.post("/v1/match/listings")
async def match_listings(body: EventBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await match.rank_listings(data, body.event_id)


@app.post("/v1/requests/suggest-tiers")
async def suggest_tiers(body: PairBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await req.suggest_tiers(data, body.event_id, body.listing_id)


@app.post("/v1/requests/draft-note")
async def draft_note(body: NoteBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await req.draft_text(req.note_loader(data, body.event_id, body.listing_id, body.items, body.returns), max_len=700)


@app.post("/v1/reports/draft")
async def draft_report(body: ReportBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await req.draft_text(req.report_loader(data, body.request_id, body.guests, body.numbers, body.photos), max_len=900)


# ---------- AI: sponsor ----------
@app.post("/v1/listings/draft-from-policy")
async def draft_from_policy(body: PolicyBody, me: Me = Depends(current_me), data=Depends(data_for)):
    if bool(body.file_path.strip()) == bool(body.text.strip()):
        fail("Send a policy file or a description, one of the two.", 422)
    with tagged(me):
        return await listing.draft_from_policy(data, body.file_path.strip(), body.text)


@app.post("/v1/listings/interpret-requirement")
async def interpret_requirement(body: TextBody, me: Me = Depends(current_me)):
    with tagged(me):
        return await listing.interpret_requirement(body.text[:500])


@app.post("/v1/listings/suggest-criteria")
async def suggest_criteria(body: ObjectiveBody, me: Me = Depends(current_me)):
    with tagged(me):
        return await listing.suggest_criteria(body.objective[:500])


@app.post("/v1/match/events")
async def match_events(body: ListingBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await match.rank_events(data, body.listing_id)


@app.post("/v1/requests/score")
async def score_request(body: RequestBody, me: Me = Depends(current_me), data=Depends(data_for)):
    """The sponsor's AI screening. Usually ready already (the worker scores each request when it arrives)."""
    with tagged(me):
        if me.is_sponsor:
            if not await db.val("select 1 from requests where id = %s and sponsor_org_id = %s", (body.request_id, me.org_id)):
                fail("That request isn't yours.", 404)
            return await screening.cached(body.request_id) or await screening.screen(body.request_id)
        return await req.score_request(data, body.request_id)


@app.post("/v1/requests/draft-decline")
async def draft_decline(body: RequestBody, me: Me = Depends(current_me), data=Depends(data_for)):
    with tagged(me):
        return await req.draft_text(req.decline_loader(data, body.request_id), max_len=700)


@app.post("/v1/ai/chat")
async def ai_chat(body: dict = Body(...), me: Me = Depends(current_me)):
    """Short free text: {input, json?} or {messages: [{role, text}], system?} → {text}."""
    messages = body.get("messages") if isinstance(body.get("messages"), list) else [{"role": "user", "text": str(body.get("input") or "")}]
    with tagged(me):
        return {"text": await gateway.chat(messages, str(body.get("system") or ""), bool(body.get("json")))}
