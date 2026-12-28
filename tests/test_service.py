"""End-to-end tests of every endpoint, with the fake model. Each test checks a rule the code enforces."""
from __future__ import annotations

from conftest import FakeData, PROPOSAL_PAGES, make_docx, make_pdf


def fields(out):
    return {f["key"]: f for f in out["fields"]}


# ---------- proposals ----------
def test_proposal_pdf_filled_with_evidence(client, proposal_pdf):
    client.state["data"] = FakeData(files={"o-myn/proposals/myh.pdf": proposal_pdf})
    r = client.post("/v1/proposals/process", json={"file_path": "o-myn/proposals/myh.pdf"})
    assert r.status_code == 200, r.text
    out = r.json()
    f = fields(out)
    assert out["status"] == "valid" and out["pages"] == 5
    assert f["name"]["value"] == "Mekong Youth Hack 2027" and f["name"]["sourcePage"] == 2
    assert f["city"]["value"] == "Phnom Penh"                      # mapped to the allowed list
    assert f["type"]["value"] == "Hackathon"
    assert f["venue"]["sourcePage"] == 2                           # the model said p.5; the quote is on p.2
    assert f["dates"]["value"] == {"start": "2027-02-13", "end": "2027-02-14"}
    assert f["guests"]["value"] == 600 and f["guestsLast"]["value"] == 380
    assert f["audience"]["value"] == "Students"
    labels = [n["label"] for n in f["needs"]["value"]]
    assert "Free laptops for every team" not in labels             # invented need dropped
    assert {"label": "Mobile data for the teams", "on": True, "source": {"page": 4}} in f["needs"]["value"]  # page corrected
    assert out["offers"].count("Logo on the backdrop") == 1
    assert "age" not in out["missing"]


def test_proposal_other_orgs_file_is_refused(client, proposal_pdf):
    client.state["data"] = FakeData(files={"o-arc/x.pdf": proposal_pdf})
    r = client.post("/v1/proposals/process", json={"file_path": "o-arc/x.pdf"})
    assert r.status_code == 403 and "your own organization" in r.json()["error"]


def test_proposal_wrong_type_and_cv(client):
    client.state["data"] = FakeData(files={"o-myn/a.xls": b"x", "o-myn/cv.docx": make_docx("Curriculum vitae\nWork experience\nSkills: Excel")})
    assert client.post("/v1/proposals/process", json={"file_path": "o-myn/a.xls"}).status_code == 415
    out = client.post("/v1/proposals/process", json={"file_path": "o-myn/cv.docx"}).json()
    assert out["status"] == "rejected" and "CV" in out["reason"]


def test_scanned_pdf_uses_ocr(client, fake_model):
    blank = make_pdf(["", ""])
    client.state["data"] = FakeData(files={"o-myn/scan.pdf": blank})
    out = client.post("/v1/proposals/process", json={"file_path": "o-myn/scan.pdf"}).json()
    assert "OcrPages" in fake_model and out["status"] == "valid" and fields(out)["guests"]["value"] == 600


def test_describe_event(client):
    out = client.post("/v1/events/describe", json={"text": "\n".join(PROPOSAL_PAGES)}).json()
    f = fields(out)
    assert out["status"] == "valid" and f["name"]["sourcePage"] is None and f["guests"]["value"] == 600
    assert client.post("/v1/events/describe", json={"text": "hi"}).json()["status"] == "rejected"


def test_rewrite_keeps_facts(client):
    out = client.post("/v1/events/rewrite-description", json={"text": "A 48-hour hackathon where 600 students build apps in Phnom Penh. The hall closes at midnight."}).json()
    assert "600" in out["text"]


# ---------- matching ----------
def test_rank_listings_order_and_bands_from_code(client):
    out = client.post("/v1/match/listings", json={"event_id": "e-myh27"}).json()
    ids = [x["id"] for x in out]
    assert ids[0] in ("l-grab", "l-smart") and ids.index("l-grab") < ids.index("l-monument")
    grab = next(x for x in out if x["id"] == "l-grab")
    # the event offers 2 of the 3 things Grab wants most, so code says Good (the model can't change that)
    assert grab["band"] == "Good" and (grab["meets"], grab["total"]) == (4, 5)
    aba = next(x for x in out if x["id"] == "l-aba")
    assert "9,999" not in aba["reason"] and "perfect fit" not in aba["reason"]  # invented number / contradiction replaced
    assert out == sorted(out, key=lambda x: -x["score"])


def test_rank_events(client):
    client.state["data"] = FakeData(org_id="o-grab")
    out = client.post("/v1/match/events", json={"listing_id": "l-grab"}).json()
    assert {x["id"] for x in out} >= {"e-myh27", "e-run"} and all(x["band"] in ("Strong", "Good", "Partial") for x in out)
    assert "e-myh26" not in {x["id"] for x in out}  # past events aren't offered


# ---------- tiers ----------
def test_tiers_obey_the_listing(client):
    out = client.post("/v1/requests/suggest-tiers", json={"event_id": "e-myh27", "listing_id": "l-grab"}).json()
    tiers = out["tiers"]
    assert 1 <= len(tiers) <= 3 and sum(t["main"] for t in tiers) == 1
    main = tiers[0]
    codes = next(i for i in main["items"] if i["giveId"] == "g-grab-codes")
    assert codes["qty"] == 1000 and codes["value"] == 1500           # capped at maxQty, valued at $1.50
    cash = next(i for i in main["items"] if i["giveId"] == "g-grab-cash")
    assert cash["value"] == 1000                                     # capped at the give's max
    assert all(i["giveId"] != "g-not-real" for t in tiers for i in t["items"])
    assert all(r["wantId"] != "w-nope" for t in tiers for r in t["returns"])
    totals = [sum(i["value"] for i in t["items"]) for t in tiers]
    assert min(totals) <= 2500                                       # Grab's $2,500 limit: one tier fits
    assert out["reason"].endswith("Change anything you like.")


# ---------- score ----------
def test_score_points_band_and_evidence(client):
    client.state["data"] = FakeData(org_id="o-grab")
    out = client.post("/v1/requests/score", json={"request_id": "r-myh-grab"}).json()
    crit = {c["name"]: c for c in out["criteria"]}
    assert crit["Need for rides"]["points"] == 35 and crit["Need for rides"]["ratingText"] == "Strong"
    assert crit["Brand visibility"]["rating"] <= 1 and crit["Brand visibility"]["evidenceQuote"] == "No evidence in the request"  # quote not in the request
    assert out["total"] == sum(c["points"] for c in out["criteria"])
    for c in out["criteria"]:
        assert c["points"] == round(c["max"] * c["rating"] / 4)
    assert len(out["questions"]) == 2 and out["firstMessage"].startswith("Hi Sokha")
    assert any(ch["requirement"] == "500+ guests" and ch["ok"] for ch in out["checks"])


def test_missed_requirement_is_never_strong(client):
    from app import rules
    sc = rules.score_from_ratings([{"name": "A", "weight": 100}], {"A": {"rating": 4}}, has_hard_miss=True)
    assert sc["total"] == 100 and sc["band"] == "Good"


# ---------- drafts ----------
def test_note_report_decline(client):
    note = client.post("/v1/requests/draft-note", json={"event_id": "e-myh27", "listing_id": "l-grab", "items": [{"label": "Ride codes", "qty": 600, "value": 900}], "returns": [{"label": "Pick-up zone"}]}).json()
    assert "600" in note["text"]
    rep = client.post("/v1/reports/draft", json={"request_id": "r-boot-smart", "guests": 650, "numbers": [{"label": "codes used", "value": 480}], "photos": [{"label": "Pick-up zone", "done": True}]}).json()
    assert "650" in rep["text"] and "480" in rep["text"]
    client.state["data"] = FakeData(org_id="o-grab")
    dec = client.post("/v1/requests/draft-decline", json={"request_id": "r-run-grab"}).json()
    assert "10,000" not in dec["text"] and dec["text"].startswith("Hi Dara")  # invented number → template


# ---------- listings ----------
def test_policy_draft_cleaned(client):
    policy = make_pdf(["Grab partnerships\nCash up to $1,000 per event.\nWe need at least 500 guests.",
                       "Ride codes: 30% off, up to $1.50 each, max 1000 codes.\nPick-up zone at the entrance (what we want most)."])
    client.state["data"] = FakeData(org_id="o-grab", files={"o-grab/policy.pdf": policy})
    out = client.post("/v1/listings/draft-from-policy", json={"file_path": "o-grab/policy.pdf"}).json()
    assert out["status"] == "valid"
    codes = next(g for g in out["gives"] if g["label"] == "Ride codes")
    assert codes["category"] == "promo" and codes["max"] == 1500 and codes["sourcePage"] == 2  # page corrected from 9
    cash = next(g for g in out["gives"] if g["label"] == "Cash")
    assert cash["max"] == 0                                                                     # $77,777 isn't in the policy
    reqs = {r["label"]: r for r in out["requirements"]}
    assert reqs["500+ guests"]["rule"] == {"kind": "minGuests", "value": 500}
    assert reqs["Events in Phnom Penh or Siem Reap"]["rule"]["value"] == ["Phnom Penh", "Siem Reap"]
    assert reqs["Weird"]["type"] == "yes_no" and "rule" not in reqs["Weird"]
    assert out["tiers"] == []  # $2,100 isn't stated in this policy


def test_policy_draft_from_words(client):
    words = ("We give ride codes, 30% off, up to $1.50 each, max 1000 codes, and some cash. In return we want a pick-up zone at the entrance. "
             "We support events in Phnom Penh or Siem Reap with at least 500 guests.")
    out = client.post("/v1/listings/draft-from-policy", json={"text": words}).json()
    assert out["status"] == "valid" and out["pages"] is None
    codes, cash = (next(g for g in out["gives"] if g["label"] == n) for n in ("Ride codes", "Cash"))
    assert codes["max"] == 1500 and cash["max"] == 0                                            # $77,777 isn't in the words
    assert all(x["sourcePage"] is None for x in out["gives"] + out["wantsBack"] + out["requirements"])   # words have no pages


def test_policy_draft_needs_one_input(client):
    post = lambda body: client.post("/v1/listings/draft-from-policy", json=body)  # noqa: E731
    assert post({}).status_code == 422 and post({"file_path": "o-grab/policy.pdf", "text": "We give ride codes to events."}).status_code == 422
    assert post({"text": "we give"}).json()["status"] == "rejected"


def test_policy_draft_words_about_something_else(client):
    from app import llm
    llm.set_fake(lambda schema, task, context: {"is_sponsorship_policy": False, "document_kind": "a recipe"})
    out = client.post("/v1/listings/draft-from-policy", json={"text": "Boil the noodles for four minutes, then add the lime."}).json()
    assert out["status"] == "rejected" and "what you give" in out["reason"]


def test_interpret_requirement_code_first(client, fake_model):
    out = client.post("/v1/listings/interpret-requirement", json={"text": "300+ guests"}).json()
    assert out["rule"] == {"kind": "minGuests", "value": 300} and "RequirementReading" not in fake_model
    assert client.post("/v1/listings/interpret-requirement", json={"text": "no alcohol at the event"}).json() == {"label": "Alcohol-free event", "type": "yes_no"}


def test_criteria_total_100(client):
    out = client.post("/v1/listings/suggest-criteria", json={"objective": "Get students to try Grab"}).json()
    assert sum(c["weight"] for c in out["criteria"]) == 100 and [c["weight"] for c in out["criteria"]] == [43, 29, 28]


# ---------- auth ----------
def test_sign_in_required():
    from fastapi.testclient import TestClient
    from app import main
    c = TestClient(main.app)
    r = c.post("/v1/events/describe", json={"text": "x"})
    assert r.status_code == 401 and r.json()["error"] == "Sign in first."
    r = c.post("/v1/events/describe", json={"text": "x"}, headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


def test_hs256_token_verified(monkeypatch):
    import asyncio
    import jwt as pyjwt
    from app import auth
    from app.config import Settings
    monkeypatch.setattr(auth, "settings", Settings(supabase_jwt_secret="s" * 32))
    tok = pyjwt.encode({"sub": "u1", "role": "authenticated", "aud": "authenticated", "exp": 9999999999}, "s" * 32, algorithm="HS256")
    assert asyncio.run(auth.verify_token(tok)).id == "u1"
