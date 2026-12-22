"""Test fixtures: the frontend's own demo data (tests/fixtures/seed.json, exported from the frontend's public/js/api/seed.js),
an in-memory stand-in for Supabase, generated proposal files, and a fake model with deliberately imperfect answers
so the tests prove the code catches them."""
from __future__ import annotations

import io
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# the backend tests use a scratch database (PG_TEST_ADMIN: a server where we may create databases)
PG_ADMIN = os.environ.get("PG_TEST_ADMIN", "postgresql://postgres@/postgres?host=/tmp/pg&port=5433")
TEST_DB = "rs_pytest"
os.environ.setdefault("DATABASE_URL", PG_ADMIN.replace("/postgres?", f"/{TEST_DB}?"))
os.environ.setdefault("DEV_AUTH", "true")
os.environ.setdefault("FILES_DIR", "/tmp/roksponsor-test-files")
os.environ.setdefault("GEMINI_API_KEY", "")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "")

from fastapi import HTTPException  # noqa: E402

SEED = json.loads((ROOT / "tests/fixtures/seed.json").read_text())
ORGS = {o["id"]: o for o in SEED["orgs"]}


def org(o):
    return {"id": o["id"], "kind": o["kind"], "name": o["name"], "short": o.get("short") or o["name"], "kindLabel": o.get("kindLabel", ""),
            "city": o.get("city", ""), "delivered": o.get("delivered", 0), "replyDays": o.get("replyDays"),
            "contact": {"name": (o.get("contact") or {}).get("name", ""), "role": (o.get("contact") or {}).get("role", "")}}


class FakeData:
    def __init__(self, org_id="o-myn", files=None):
        self.org_id = org_id
        self.files = files or {}

    async def my_org(self):
        return self.org_id

    async def get_event(self, event_id):
        e = next((x for x in SEED["events"] if x["id"] == event_id), None)
        if not e:
            raise HTTPException(404, "That event wasn't found, or it isn't yours to see.")
        return {**e, "org": org(ORGS[e["orgId"]])}

    async def get_listing(self, listing_id):
        l = next((x for x in SEED["listings"] if x["id"] == listing_id), None)
        if not l:
            raise HTTPException(404, "That listing wasn't found.")
        return {**l, "org": org(ORGS[l["orgId"]])}

    async def published_listings(self):
        return [{**l, "org": org(ORGS[l["orgId"]])} for l in SEED["listings"] if l.get("published")]

    async def open_events(self):
        return [{**e, "org": org(ORGS[e["orgId"]])} for e in SEED["events"] if e.get("listed") and not e.get("past")]

    async def get_request(self, request_id):
        r = next((x for x in SEED["requests"] if x["id"] == request_id), None)
        if not r:
            raise HTTPException(404, "That request wasn't found.")
        return {**r, "event": await self.get_event(r["eventId"]), "listing": await self.get_listing(r["listingId"]),
                "organizer": org(ORGS[r["orgId"]]), "sponsor": org(ORGS[r["sponsorOrgId"]])}

    async def download(self, path):
        if not path.startswith(self.org_id + "/"):
            raise HTTPException(403, "You can only use files from your own organization.")
        if path not in self.files:
            raise HTTPException(404, "That file wasn't found. Upload it again.")
        return self.files[path]


PROPOSAL_PAGES = [
    "Mekong Youth Hack 2027\nSponsorship proposal\nA 48-hour hackathon for university students in Phnom Penh.",
    "Event: Mekong Youth Hack 2027\nDates: 13-14 February 2027\nVenue: Raintree Hall, Toul Kork, Phnom Penh",
    "We expect 600 students aged 18-24. Last year 380 students came.\nThe hall closes at midnight on day one, so many students need a ride home.",
    "What we need\n- Rides home for students after midnight\n- Cash for late-night shuttle buses\n- Mobile data for the teams",
    "What sponsors get\n- Pick-up zone at the main entrance\n- Announcement posts on our pages\n- Logo on the backdrop",
]


def make_pdf(pages: list[str]) -> bytes:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    for p in pages:
        pdf.add_page()
        pdf.multi_cell(0, 8, p)
    return bytes(pdf.output())


def make_docx(text: str) -> bytes:
    from docx import Document
    d = Document()
    for line in text.split("\n"):
        d.add_paragraph(line)
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


@pytest.fixture
def proposal_pdf():
    return make_pdf(PROPOSAL_PAGES)


@pytest.fixture(autouse=True)
def fake_model():
    """A fake Gemini. Answers are realistic but imperfect on purpose (wrong page numbers, a made-up need,
    lower-case city, an invented number, a give the sponsor doesn't have, quantities over the limit)."""
    from app import llm
    from app.schemas import (CriteriaDraft, EventExtraction, OcrPages, PolicyDraft, Reasons, RequirementReading, ScoreDraft, TextDraft, TiersDraft)

    calls = []

    def fake(schema, task, context):
        calls.append(schema.__name__)
        if schema is EventExtraction:
            if "CV" in context or "Curriculum" in context:
                return {"is_event_proposal": False, "document_kind": "a CV", **{k: {"value": ""} for k in ("name", "type", "city", "venue", "start_date", "end_date", "audience", "age", "description")},
                        "guests": {}, "guests_last": {}, "needs": [], "offers": []}
            return {
                "is_event_proposal": True, "document_kind": "",
                "name": {"value": "Mekong Youth Hack 2027", "page": 2, "quote": "Event: Mekong Youth Hack 2027"},
                "type": {"value": "hackathon", "page": 1, "quote": "A 48-hour hackathon"},
                "city": {"value": "phnom penh", "page": 1, "quote": "in Phnom Penh"},
                "venue": {"value": "Raintree Hall, Toul Kork", "page": 5, "quote": "Venue: Raintree Hall, Toul Kork"},   # wrong page: really p.2
                "start_date": {"value": "2027-02-13", "page": 2, "quote": "Dates: 13-14 February 2027"},
                "end_date": {"value": "2027-02-14", "page": 2, "quote": "Dates: 13-14 February 2027"},
                "guests": {"value": 600, "page": 3, "quote": "We expect 600 students"},
                "guests_last": {"value": 380, "page": 3, "quote": "Last year 380 students came"},
                "audience": {"value": "University students", "page": 1, "quote": "for university students"},
                "age": {"value": "18–24", "page": 3, "quote": "students aged 18-24"},
                "description": {"value": "A 48-hour hackathon in Phnom Penh. The hall closes at midnight, so many students need a ride home.", "page": 3, "quote": "The hall closes at midnight on day one"},
                "needs": [{"label": "Rides home for students after midnight", "page": 4, "quote": "Rides home for students after midnight"},
                          {"label": "Free laptops for every team", "page": 4, "quote": "Free laptops for every team"},          # invented
                          {"label": "Mobile data for the teams", "page": 2, "quote": "Mobile data for the teams"}],               # wrong page
                "offers": ["Pick-up zone at the main entrance", "Announcement posts", "Logo on the backdrop", "Logo on the backdrop"],
            }
        if schema is Reasons:
            ids = [x["id"] for x in json.loads(context.split("<matches>\n", 1)[1].rsplit("\n</matches>", 1)[0])]
            return {"reasons": [{"id": i, "reason": ("A perfect fit with 9,999 riders." if i == "l-aba" else "“The hall closes at midnight”: they give rides home.")} for i in ids]}
        if schema is TiersDraft:
            return {"tiers": [
                {"name": "Ride partner", "main": True, "items": [{"giveId": "g-grab-codes", "qty": 5000}, {"giveId": "g-grab-zone"}, {"giveId": "g-grab-cash", "value": 2000}, {"giveId": "g-not-real", "value": 999}],
                 "returns": [{"wantId": "w-grab-zone"}, {"wantId": "w-grab-post", "qty": 2}, {"wantId": "w-nope"}]},
                {"name": "Ride partner too", "main": True, "items": [{"giveId": "g-grab-codes", "qty": 400}], "returns": [{"wantId": "w-grab-post"}]},
            ], "reason": "Your proposal says the hall closes at midnight (p.4). Grab gives ride codes."}
        if schema is ScoreDraft:
            return {"ratings": [{"name": "Need for rides", "rating": 4, "evidenceQuote": "The hall closes at midnight on day one"},
                                {"name": "Audience size", "rating": 3, "evidenceQuote": "Expected guests: 600"},
                                {"name": "Brand visibility", "rating": 4, "evidenceQuote": "a giant billboard on the highway"},  # not in the request
                                {"name": "Organizer track record", "rating": 2, "evidenceQuote": "3 sponsorships delivered"},
                                {"name": "Value for money", "rating": 3, "evidenceQuote": "Asks: $2,100"}],
                    "summary": "A mid-sized hackathon where students need rides home after midnight.",
                    "questions": ["Where would the pick-up zone be?", "How do codes reach students?", "Third question"],
                    "firstMessage": "Hi Sokha, Grab would like to support Mekong Youth Hack 2027. Where would the pick-up zone be?"}
        if schema is TextDraft:
            if "Rewrite" in task:
                return {"text": "A 48-hour hackathon for 600 students in Phnom Penh. The hall closes at midnight, so students need rides home."}
            if "report" in task:
                return {"text": "650 people came, 50 more than planned. 480 codes were used. Grab got a pick-up zone, with photos attached. Thank you."}
            if "declin" in task:
                return {"text": "Hi Dara, thank you for thinking of Grab. We can give 10,000 codes next year."}  # invents a number
            return {"text": "The hall closes at midnight, so 600 students need a safe ride home. We'd love Grab to be our ride partner."}
        if schema is PolicyDraft:
            return {"is_sponsorship_policy": True, "title": "Ride codes so your guests get home",
                    "gives": [{"category": "promo codes", "label": "Ride codes", "detail": "30% off", "unitValue": 1.5, "maxQty": 1000, "page": 9, "quote": "Ride codes: 30% off, up to $1.50"},
                              {"category": "cash", "label": "Cash", "max": 77777, "page": 2, "quote": "Cash up to $1,000"}],
                    "wantsBack": [{"label": "Pick-up zone at the entrance", "starred": True, "page": 3, "quote": "Pick-up zone at the entrance"}],
                    "requirements": [{"label": "500+ guests", "type": "rule", "rule": {"kind": "minGuests", "value": "500"}, "page": 1, "quote": "at least 500 guests"},
                                     {"label": "Events in Phnom Penh or Siem Reap", "type": "rule", "rule": {"kind": "city", "value": "phnom penh, Siem reap, Mars"}},
                                     {"label": "Guests get the code before the event", "type": "yes_no"},
                                     {"label": "Weird", "type": "rule", "rule": {"kind": "astrology", "value": "x"}}],
                    "tiers": [{"name": "Ride partner", "total": 2100, "summary": "600 codes and a pick-up zone"}]}
        if schema is RequirementReading:
            return {"label": "Alcohol-free event", "type": "yes_no"}
        if schema is CriteriaDraft:
            return {"criteria": [{"name": "Need for rides", "description": "Guests need transport.", "weight": 3},
                                 {"name": "Audience size", "description": "Number of guests.", "weight": 2},
                                 {"name": "Visibility", "description": "Logo and posts.", "weight": 2}]}
        if schema is OcrPages:
            return {"pages": PROPOSAL_PAGES}
        raise AssertionError(f"unexpected schema {schema.__name__}")

    llm.set_fake(fake)
    yield calls
    llm.set_fake(None)


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    from app import main
    from app.auth import Me, current_me

    state = {"data": FakeData()}
    main.app.dependency_overrides[current_me] = lambda: Me(user_id="u-sokha", org_id=state["data"].org_id, role="organizer", name="Sokha", email="")
    main.app.dependency_overrides[main.data_for] = lambda: state["data"]
    c = TestClient(main.app)
    c.state = state
    yield c
    main.app.dependency_overrides.clear()


# ---------- a real database for the backend tests ----------
def _psql(dbname: str, sql_file: str | None = None, sql: str | None = None):
    import psycopg
    url = PG_ADMIN.replace("/postgres?", f"/{dbname}?")
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(open(sql_file).read() if sql_file else sql)


@pytest.fixture(scope="session")
def database():
    """A fresh database: Supabase stand-in, the schema (loaded twice: it must be re-runnable) and the demo data."""
    try:
        _psql("postgres", sql=f"drop database if exists {TEST_DB} with (force)")
        _psql("postgres", sql=f"create database {TEST_DB}")
    except Exception as e:
        pytest.skip(f"no Postgres for the backend tests ({e})")
    _psql(TEST_DB, str(ROOT / "database/test/supabase_stub.sql"))
    _psql(TEST_DB, str(ROOT / "database/schema.sql"))
    _psql(TEST_DB, str(ROOT / "database/schema.sql"))
    seed = subprocess.run(["node", "database/seed/seed.mjs", "--sql", "--with-users"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    _psql(TEST_DB, sql=seed)
    return os.environ["DATABASE_URL"]


@pytest.fixture(scope="session")
def api(database):
    """The real app on the test database, with the worker run on demand (api.drain())."""
    from fastapi.testclient import TestClient
    from app import jobs, main
    with TestClient(main.app) as c:
        def sign_in(email):
            r = c.post("/v1/auth/dev-sign-in", json={"email": email, "password": "demo1234"})
            assert r.status_code == 200, r.text
            return {"Authorization": "Bearer " + r.json()["access_token"]}
        c.sign_in = sign_in
        c.drain = lambda: c.portal.call(jobs.drain)
        c.sql = lambda q, *a: c.portal.call(_sql, q, a)
        yield c


async def _sql(q, args):
    from app import db
    return await db.all(q, args or None)
