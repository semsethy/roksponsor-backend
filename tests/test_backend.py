"""The whole backend on a real Postgres: business rules, privacy, credits, the bot, the job queue and the three agents.
Each test continues from the state the previous one left (the request loop runs in order)."""
from __future__ import annotations

import pytest

SOKHA = "sokha@demo.roksponsor.app"      # organizer, Mekong Youth Network (40 FC)
DARA = "dara@demo.roksponsor.app"        # organizer, Angkor Runners Club
GRAB = "grab@demo.roksponsor.app"        # sponsor, Grab Cambodia
pytestmark = pytest.mark.usefixtures("database")
S: dict = {}


def ids(api):
    if not S:
        row = lambda q, *a: api.sql(q, *a)[0]["id"]  # noqa: E731
        S["myh"] = row("select id from events where name = 'Mekong Youth Hack 2027'")
        S["boot"] = row("select id from events where name = 'Youth Digital Skills Bootcamp'")
        S["startup"] = row("select id from events where name = 'Startup Weekend Phnom Penh 2027'")
        S["l_lucky"] = row("select l.id from listings l join orgs o on o.id = l.org_id where o.name = 'Lucky Market'")
        S["l_grab"] = row("select l.id from listings l join orgs o on o.id = l.org_id where o.name = 'Grab Cambodia'")
        S["r_aba"] = row("select r.id from requests r join orgs o on o.id = r.sponsor_org_id join events e on e.id = r.event_id where o.name = 'ABA Bank' and e.name = 'Mekong Youth Hack 2027'")
        S["r_grab_talk"] = row("select r.id from requests r join orgs o on o.id = r.sponsor_org_id join events e on e.id = r.event_id where o.name = 'Grab Cambodia' and e.name = 'Mekong Youth Hack 2027'")
    return S


def test_browser_has_no_table_access_and_config_has_no_secrets(api):
    assert api.sql("select has_table_privilege('authenticated', 'requests', 'select') as ok")[0]["ok"] is False
    assert api.sql("select has_table_privilege('anon', 'profiles', 'select') as ok")[0]["ok"] is False
    cfg = api.get("/config").json()
    assert set(cfg) == {"supabaseUrl", "supabaseAnonKey", "devAuth", "demoBanner", "api"}
    assert api.get("/v1/me").status_code == 401
    assert api.post("/v1/auth/dev-sign-in", json={"email": SOKHA, "password": "nope"}).status_code == 401
    assert len(api.get("/v1/demo-accounts").json()) == 13
    public = api.get("/v1/listings").json()                        # signed out: listings, but no contact details
    assert public and all(l["org"]["org_contacts"] is None for l in public)


def test_session_and_roles(api):
    h = api.sign_in(SOKHA)
    me = api.get("/v1/me", headers=h).json()
    assert me["profile"]["role"] == "organizer" and me["org"]["name"] == "Mekong Youth Network"
    assert "telegram_user_id" not in me["profile"]
    assert api.get("/v1/budget", headers=h).status_code == 403          # a sponsor's budget is private
    assert api.get("/v1/listings/mine", headers=h).status_code == 403
    w = api.get("/v1/wallet", headers=h).json()
    assert w["fc"] >= 40 and w["requestsLeft"] == w["fc"] // 10     # 40, plus any refund for old unopened requests


def test_signed_in_people_see_telegram_and_email_but_the_phone_waits(api):
    s = ids(api)
    g = api.sign_in(GRAB)
    api.sql("update org_contacts set telegram = 'sokha_myn', phone = '+855 12 000 000' where org_id = (select id from orgs where name = 'Mekong Youth Network')")
    sent = [r for r in api.get("/v1/requests", headers=g).json() if r["status"] == "sent"][0]
    seen = sent["organizer"]["org_contacts"]
    assert sent["contact"] is None and seen is not None and "telegram" in seen and "email" in seen
    ev = api.get(f"/v1/events/{s['myh']}", headers=g).json()["org"]["org_contacts"]
    assert ev["telegram"] == "sokha_myn" and ev["email"] and ev["phone"] is not None     # Grab and Sokha are talking on a request
    talking = api.get(f"/v1/requests/{s['r_grab_talk']}", headers=g).json()
    assert talking["contact"]["telegram"] and talking["organizer"]["org_contacts"] is not None
    assert api.get(f"/v1/requests/{s['r_aba']}", headers=g).json() is None            # not Grab's
    assert api.get(f"/v1/requests/{s['r_aba']}", headers=api.sign_in(DARA)).json() is None


def test_visitors_look_around_first(api):
    """Not signed in: lists and one sponsor or event are open, with the closed parts left out and counted."""
    s = ids(api)
    lst = api.get("/v1/listings").json()
    assert lst and all(l["past"] == [] and "tiers" not in l and all(q["type"] == "rule" for q in l["requirements"]) for l in lst)
    grab = api.get(f"/v1/listings/{s['l_grab']}").json()
    assert grab["org"]["org_contacts"] is None and len(grab["gives"]) == 2 and len(grab["wants"]) == 2
    assert all(w.get("starred") for w in grab["wants"])                    # what they want most comes first
    assert grab["locked"]["gives"] == 3 and grab["locked"]["wants"] == 6 and grab["locked"]["rules"] >= 4 and grab["locked"]["past"] == 2
    assert len(grab["requirements"]) <= 3 and grab["locked"]["worth"] == 2500 and grab["locked"]["cash"] == 1000 and len(grab["past"]) == 1 and grab["past"][0]["img"]
    ev = api.get(f"/v1/events/{s['startup']}").json()
    assert ev["org"]["org_contacts"] is None and len(ev["needs"]) <= 2 and "proposal" not in ev and ev["locked"]["needs"] >= len(ev["needs"])
    assert all("proposal" not in e for e in api.get("/v1/events/open").json())
    assert api.get("/v1/events/00000000-0000-0000-0000-000000000000").status_code == 404
    hidden = api.sql("select id from events where not listed limit 1")
    if hidden:
        assert api.get(f"/v1/events/{hidden[0]['id']}").status_code == 404   # a hidden event stays hidden
    full = api.get(f"/v1/listings/{s['l_grab']}", headers=api.sign_in(SOKHA)).json()
    assert len(full["gives"]) == 3 and "locked" not in full and full["org"]["org_contacts"] is not None


def test_send_request_spends_credits_and_queues_screening(api):
    s = ids(api)
    h = api.sign_in(SOKHA)
    draft = {"tiers": [{"id": "t1", "name": "Snacks", "main": True, "items": [{"label": "Water", "value": 300}], "returns": [{"label": "Logo"}]},
                       {"id": "t2", "name": "Big", "items": [{"label": "Water", "value": 600}], "returns": []}],
             "note": "Students stay all night.", "telegram": "@sokha_myn", "answers": {}}
    before = api.get("/v1/wallet", headers=h).json()["fc"]
    assert api.put(f"/v1/drafts/{s['myh']}/{s['l_lucky']}", headers=h, json={"draft": draft}).status_code == 200
    r = api.post("/v1/requests", headers=h, json={"eventId": s["myh"], "listingId": s["l_lucky"]})
    assert r.status_code == 200, r.text
    req = r.json()
    S["r_new"] = req["id"]
    assert req["status"] == "sent" and req["paid_fc"] == 10 and "screening" not in req
    assert api.get("/v1/wallet", headers=h).json()["fc"] == before - 10
    assert api.get(f"/v1/drafts/{s['myh']}/{s['l_lucky']}", headers=h).json() is None        # the draft is used up
    again = api.post("/v1/requests", headers=h, json={"eventId": s["myh"], "listingId": s["l_lucky"]})
    assert again.status_code == 400
    # the worker screens it for the sponsor; the organizer never sees the screening
    assert api.sql("select count(*) as n from jobs where kind = 'screen_request' and status = 'queued'")[0]["n"] == 1
    api.drain()
    lucky = api.sign_in("lucky@demo.roksponsor.app") if api.sql("select 1 from profiles where email = 'lucky@demo.roksponsor.app'") else None
    sc = api.sql("select screening from requests where id = %s", req["id"])[0]["screening"]
    assert sc and sc["band"] in ("Strong", "Good", "Partial") and 0 <= sc["total"] <= 100
    assert "screening" not in api.get(f"/v1/requests/{req['id']}", headers=h).json()
    if lucky:
        assert api.get(f"/v1/requests/{req['id']}", headers=lucky).json()["screening"]["band"] == sc["band"]


def test_not_enough_credits(api):
    s = ids(api)
    h = api.sign_in(SOKHA)
    api.sql("update wallets set fc = 5 where org_id = (select org_id from profiles where email = %s)", SOKHA)
    r = api.put(f"/v1/drafts/{s['startup']}/{s['l_grab']}", headers=h, json={"draft": {"tiers": [{"id": "t", "items": [{"label": "x", "value": 1}]}], "telegram": "a"}})
    assert r.status_code == 400 and "your own events" in r.json()["error"]          # not Sokha's event
    api.put(f"/v1/drafts/{s['boot']}/{s['l_grab']}", headers=h, json={"draft": {"tiers": [{"id": "t", "items": [{"label": "x", "value": 1}]}], "telegram": "a"}})
    r = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_grab"]})
    assert r.status_code == 400 and "Sending costs 10 FC and you have 5" in r.json()["error"]
    api.sql("update wallets set fc = 30 where org_id = (select org_id from profiles where email = %s)", SOKHA)


def test_the_loop_open_talk_agree_undo_report(api):
    s = ids(api)
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    api.put(f"/v1/drafts/{s['boot']}/{s['l_grab']}", headers=h, json={"draft": {
        "tiers": [{"id": "a", "name": "Small", "main": True, "items": [{"label": "Ride codes", "value": 400}]},
                  {"id": "b", "name": "Large", "items": [{"label": "Ride codes", "value": 900}]}], "telegram": "@sokha_myn", "phone": "+855 12 345 678"}})
    rid = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_grab"]}).json()["id"]
    assert api.post(f"/v1/requests/{rid}/agree", headers=h, json={}).status_code == 400            # can't agree before talking
    assert api.post(f"/v1/requests/{rid}/open", headers=h).status_code == 403                    # organizers don't open
    r = api.post(f"/v1/requests/{rid}/open", headers=g).json()
    assert r["status"] == "opened" and r["history"][-1]["by_side"] == "system"
    assert r["contact"] is None
    talk = api.post(f"/v1/requests/{rid}/talk", headers=g, json={"firstMessage": "Hi Sokha, Grab would like to help."}).json()
    assert talk["mode"] == "link" and talk["url"] == "https://t.me/sokha_myn"
    r = api.get(f"/v1/requests/{rid}", headers=g).json()
    assert r["status"] == "talking" and r["contact"]["phone"] == "+855 12 345 678"
    r = api.post(f"/v1/requests/{rid}/agree", headers=g, json={"tierId": "b"}).json()
    assert r["status"] == "agreed" and r["agreed"]["total"] == 900 and [t["main"] for t in r["tiers"]] == [False, True]
    assert r["history"][-1]["note"] == "Tier: Large"
    assert api.post(f"/v1/requests/{rid}/undo-agree", headers=h).json()["status"] == "talking"
    assert api.post(f"/v1/requests/{rid}/agree", headers=h, json={"tierId": "b"}).json()["status"] == "agreed"
    assert api.post(f"/v1/requests/{rid}/report", headers=h, json={"report": {"summary": " "}}).status_code == 400
    assert api.post(f"/v1/requests/{rid}/report", headers=g, json={"report": {"summary": "x"}}).status_code == 403
    before = api.get("/v1/me", headers=h).json()["org"]["delivered"]
    r = api.post(f"/v1/requests/{rid}/report", headers=h, json={"report": {"summary": "650 came.", "proofs": [{"label": "Zone", "preview": "data:x"}]}}).json()
    assert r["status"] == "done" and r["report"]["proofs"] == [{"label": "Zone"}]
    assert api.get("/v1/me", headers=h).json()["org"]["delivered"] == before + 1
    texts = [n["text"] for n in api.get("/v1/notifications", headers=g).json()]
    assert any("sent the report" in t for t in texts)


def test_protected_fields_and_decline(api):
    s = ids(api)
    g = api.sign_in(GRAB)
    before = api.get("/v1/me", headers=g).json()["org"]
    org = api.patch("/v1/org", headers=g, json={"about": "Rides.", "desk_status": "waiting", "delivered": 99, "demo": False}).json()
    assert org["about"] == "Rides." and (org["desk_status"], org["delivered"], org["demo"]) == (before["desk_status"], before["delivered"], before["demo"])
    r = [x for x in api.get("/v1/requests", headers=g).json() if x["status"] == "sent"][0]
    out = api.post(f"/v1/requests/{r['id']}/decline", headers=g, json={"text": "Not this quarter."}).json()
    assert out["status"] == "not_a_fit" and out["decline"]["text"] == "Not this quarter."
    assert api.post(f"/v1/requests/{r['id']}/talk", headers=g, json={}).status_code == 400


def test_credits_buy_and_refund_once(api):
    h = api.sign_in(SOKHA)
    fc = api.get("/v1/wallet", headers=h).json()["fc"]
    assert api.post("/v1/wallet/buy", headers=h, json={"packId": "p120"}).json()["fc"] == fc + 140
    api.sql("update requests set created_at = now() - interval '20 days' where id = %s", S["r_new"])
    w = api.get("/v1/wallet", headers=h).json()
    assert w["fc"] == fc + 150 and w["ledger"][0]["text"].startswith("Refund:")
    assert api.get("/v1/wallet", headers=h).json()["fc"] == fc + 150                 # once only
    assert api.post("/v1/wallet/buy", headers=api.sign_in(GRAB), json={"packId": "p120"}).status_code == 403


def test_plan_and_budget(api):
    g = api.sign_in(GRAB)
    b = api.post("/v1/billing/plan", headers=g, json={"planId": "starter"}).json()
    assert b["next_plan"] == "starter"
    assert api.post("/v1/billing/plan", headers=g, json={"planId": b["plan"]}).json()["next_plan"] is None
    bud = api.put("/v1/budget", headers=g, json={"period": "Q1", "cash": 5000, "inkind": 2000}).json()
    assert bud["total"] == 7000 and bud["left"] <= 7000


def test_telegram_username_is_required_and_checked(api):
    s = ids(api)
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    org_s = api.sql("select org_id from profiles where email = %s", SOKHA)[0]["org_id"]
    api.sql("update org_contacts set telegram = null where org_id = %s", org_s)
    ev = api.get(f"/v1/events/{s['myh']}", headers=h).json()
    body = {"id": ev["id"], "name": ev["name"], "start": ev.get("start_date"), "listed": True}
    r = api.post("/v1/events", headers=h, json=body)
    assert r.status_code == 400 and "Telegram" in r.json()["error"]
    r = api.post("/v1/events", headers=h, json={**body, "telegram": "+855 12 345 678"})
    assert r.status_code == 400 and "phone number" in r.json()["error"]
    r = api.post("/v1/events", headers=h, json={**body, "telegram": "https://t.me/Sokha_MYN"})
    assert r.status_code == 200, r.text
    assert api.sql("select telegram from org_contacts where org_id = %s", org_s)[0]["telegram"] == "Sokha_MYN"
    api.post("/v1/events", headers=h, json=body).raise_for_status()                       # saved once, it stays
    # a sponsor can't publish without one either
    org_g = api.sql("select org_id from profiles where email = %s", GRAB)[0]["org_id"]
    api.sql("update org_contacts set telegram = null where org_id = %s", org_g)
    mine = api.get("/v1/listings/mine", headers=g).json()
    listing = {"title": mine["title"], "gives": mine["gives"], "criteria": mine["criteria"]}
    r = api.put("/v1/listings/mine", headers=g, json={"listing": listing, "publish": True})
    assert r.status_code == 400 and "Telegram" in r.json()["error"]
    assert api.put("/v1/listings/mine", headers=g, json={"listing": {**listing, "telegram": "@grab_partners"}, "publish": True}).status_code == 200
    assert api.get(f"/v1/listings/{mine['id']}", headers=h).json()["org"]["org_contacts"]["telegram"] == "grab_partners"


def test_owners_are_emailed_about_requests_and_invites(api):
    from app.services import mail
    sent = []

    async def fake_send(to, subject, html_body, text, reply_to=None):
        sent.append({"to": to, "subject": subject, "html": html_body, "reply_to": reply_to})
        return True
    real, mail.send = mail.send, fake_send
    try:
        s = ids(api)
        h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
        api.sql("update org_contacts set telegram = 'sokha_myn' where org_id = (select org_id from profiles where email = %s)", SOKHA)
        api.sql("update notifications set emailed_at = now() where emailed_at is null")
        api.sql("delete from requests where event_id = %s and listing_id = %s", s["boot"], s["l_lucky"])
        draft = {"tiers": [{"id": "t1", "name": "Snacks", "main": True, "items": [{"label": "Water", "value": 300}], "returns": []}],
                 "note": "Our students code all night.", "answers": {}}
        api.put(f"/v1/drafts/{s['boot']}/{s['l_lucky']}", headers=h, json={"draft": draft}).raise_for_status()
        r = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_lucky"]})
        assert r.status_code == 200, r.text
        api.post("/v1/invites", headers=g, json={"eventId": s["myh"]})
        api.drain()
        new = [m for m in sent if "asks Lucky Market" in m["subject"]]
        assert new and "Our students code all night." in new[0]["html"] and "@sokha_myn" in new[0]["html"]
        assert new[0]["reply_to"]
        lucky_emails = api.sql("""select distinct lower(email) as e from profiles where org_id = (select org_id from listings where id = %s)""", s["l_lucky"])
        assert set(new[0]["to"]) >= {x["e"] for x in lucky_emails}
        assert any("wants to sponsor" in m["subject"] and SOKHA in m["to"] for m in sent)
        # opening a request isn't worth an email, saying yes is
        before = len(sent)
        rid = r.json()["id"]
        lucky = api.sign_in("lucky@demo.roksponsor.app")
        api.post(f"/v1/requests/{rid}/open", headers=lucky)
        out = api.post(f"/v1/requests/{rid}/talk", headers=lucky, json={"firstMessage": "We can bring water."}).json()
        assert out["url"] == "https://t.me/sokha_myn"
        api.drain()
        news = sent[before:]
        assert len(news) == 1 and "is interested" in news[0]["subject"] and "We can bring water." in news[0]["html"]
    finally:
        mail.send = real


def test_proactive_matching_suggests_both_sides(api):
    s = ids(api)
    api.sql("delete from suggestions")
    api.sql("delete from jobs")
    dara = api.sign_in("dara@demo.roksponsor.app")
    ev = api.get(f"/v1/events/{s['myh']}", headers=api.sign_in(SOKHA)).json()
    assert ev["org"]["name"] == "Mekong Youth Network"
    lucky_listing = api.get(f"/v1/listings/{s['l_lucky']}", headers=dara).json()
    # Lucky Market republishes its listing: the matching agent runs and tells organizers whose events fit
    api.sql("update listings set published = true where id = %s", s["l_lucky"])
    from app import jobs
    api.portal.call(jobs.enqueue, "match_listing", {"listing_id": s["l_lucky"]})
    api.drain()
    rows = api.sql("select kind, band, score, similarity, reasons, org_id, event_id from suggestions where listing_id = %s", s["l_lucky"])
    assert rows, "no suggestions"
    assert {r["kind"] for r in rows} == {"listing_for_event", "event_for_listing"}
    assert all(r["band"] in ("Strong", "Good") and r["score"] >= 55 and r["reasons"] for r in rows)
    # pairs that already have a request are never suggested
    assert not api.sql("""select 1 from suggestions s join requests r on r.event_id = s.event_id and r.listing_id = s.listing_id
                          where r.status <> 'withdrawn'""")
    org_with = api.sql("select o.name from suggestions s join orgs o on o.id = s.org_id where s.kind = 'listing_for_event' and s.listing_id = %s limit 1", s["l_lucky"])
    assert lucky_listing["title"]
    if org_with:
        email = api.sql("select email from profiles p join orgs o on o.id = p.org_id where o.name = %s limit 1", org_with[0]["name"])[0]["email"]
        h = api.sign_in(email)
        sug = api.get("/v1/suggestions", headers=h).json()
        assert sug and sug[0]["listing"]["org"]["name"] == "Lucky Market"
        assert any("New match for" in n["text"] for n in api.get("/v1/notifications", headers=h).json())
        assert api.post(f"/v1/suggestions/{sug[0]['id']}", headers=h, json={"status": "dismissed"}).json()["ok"]
        assert all(x["id"] != sug[0]["id"] for x in api.get("/v1/suggestions", headers=h).json())
    assert api.sql("select count(*) as n from embeddings")[0]["n"] > 0


def test_only_asked_sponsors_open_the_proposal(api):
    s, h = ids(api), api.sign_in(SOKHA)
    up = api.post("/v1/files", headers=h, files={"file": ("Deck.pdf", b"%PDF-1.4 deck", "application/pdf")}, data={"kind": "proposals"}).json()
    ev = next(e for e in api.get("/v1/events/mine", headers=h).json() if e["id"] == s["myh"])
    save = lambda **k: api.post("/v1/events", headers=h, json={"id": ev["id"], "name": ev["name"], "start": ev["start_date"], "end": ev["end_date"], **{x: ev[x] for x in (  # noqa: E731
        "type", "city", "venue", "guests", "audience", "age", "description", "needs", "offers", "tiers", "cover", "fields", "extra", "proposal")}, "guestsLast": ev["guests_last"], **k})
    link = f"/v1/events/{ev['id']}/proposal"
    try:
        assert save(proposal={"name": "Deck.pdf", "path": up["path"]}).status_code == 200
        for who in (SOKHA, GRAB):                                                     # the owner, and a sponsor they asked
            got = api.get(link, headers=api.sign_in(who)).json()
            assert got["name"] == "Deck.pdf"
            f = api.get(got["url"].removeprefix("/api"))
            assert f.content == b"%PDF-1.4 deck" and f.headers["content-type"] == "application/pdf"
        assert api.get(link, headers=api.sign_in(DARA)).status_code == 404            # another organizer
        assert api.get(link).status_code == 401                                       # not signed in
        other = api.sql("select id::text as id from orgs where name = 'Grab Cambodia'")[0]["id"]
        for bad in (f"{other}/policies/secret.pdf", up["path"].split("/")[0] + "/../" + other + "/x.pdf"):
            save(proposal={"name": "x", "path": bad})                                 # a path to someone else's file never opens
            assert api.get(link, headers=h).status_code == 403
        save(proposal={"name": "Old.pdf"})
        assert "isn't on RokSponsor" in api.get(link, headers=h).json()["error"]
        # their own cover photo: a small JPG or PNG
        assert save(cover="data:image/jpeg;base64,AAAA").json()["cover"] == "data:image/jpeg;base64,AAAA"
        assert save(cover="data:text/html;base64,AAAA").status_code == 400
        assert save(cover="data:image/png;base64," + "A" * 400_001).status_code == 400
    finally:
        assert save().status_code == 200


def test_live_proposal_link_is_signed_for_ten_minutes(monkeypatch):
    import asyncio
    import dataclasses

    from app import data
    seen = {}

    async def post(self, url, headers=None, json=None):
        seen.update(url=url, headers=headers, json=json)
        return data.httpx.Response(200, json={"signedURL": "/object/sign/files/o1/proposals/a%20b.pdf?token=t"})
    monkeypatch.setattr(data, "settings", dataclasses.replace(data.settings, supabase_url="https://x.supabase.co", supabase_service_role_key="sb_test"))
    monkeypatch.setattr(data.httpx.AsyncClient, "post", post)
    url = asyncio.run(data.open_link("o1", "o1/proposals/a b.pdf"))
    assert url == "https://x.supabase.co/storage/v1/object/sign/files/o1/proposals/a%20b.pdf?token=t"
    assert seen["url"].endswith("/object/sign/files/o1/proposals/a%20b.pdf") and seen["json"] == {"expiresIn": 600}


def test_saving_an_event_queues_matching(api):
    s = ids(api)
    h = api.sign_in(SOKHA)
    ev = api.get(f"/v1/events/{s['boot']}", headers=h).json()
    out = api.post("/v1/events", headers=h, json={"id": ev["id"], "name": ev["name"], "start": ev["start_date"], "city": ev["city"], "guests": ev["guests"],
                                                  "needs": ev["needs"], "offers": ev["offers"], "description": ev["description"]}).json()
    assert out["name"] == ev["name"]
    assert api.sql("select count(*) as n from jobs where kind = 'match_event' and payload->>'event_id' = %s", s["boot"])[0]["n"] == 1
    assert api.post("/v1/events", headers=api.sign_in(GRAB), json={"name": "x"}).status_code == 403
    assert api.post("/v1/events", headers=api.sign_in(DARA), json={"id": s["boot"], "name": "Hijack"}).status_code == 404


def test_follow_up_agent_pauses_for_approval(api):
    s = ids(api)
    h, aba = api.sign_in(SOKHA), None
    api.sql("update requests set created_at = now() - interval '10 days', updated_at = now() - interval '10 days', refunded = false, nudges = 0, last_nudge_at = null where id = %s", s["r_aba"])
    api.portal.call(__import__("app.jobs", fromlist=["enqueue"]).enqueue, "follow_up_scan", {})
    api.drain()
    pend = api.get("/v1/approvals", headers=h).json()
    mine = [a for a in pend if a["request_id"] == s["r_aba"]]
    assert len(mine) == 1 and mine[0]["draft"]["text"] and "ABA" in mine[0]["draft"]["reason"]
    assert "Grab" not in mine[0]["draft"]["text"]     # the fake AI wrote about Grab: the check replaced it with the plain draft
    assert any("ready for your OK" in n["text"] for n in api.get("/v1/notifications", headers=h).json())
    # nothing reached the sponsor yet; a second scan doesn't make a second draft
    api.portal.call(__import__("app.jobs", fromlist=["enqueue"]).enqueue, "follow_up_scan", {})
    api.drain()
    assert len([a for a in api.get("/v1/approvals", headers=h).json() if a["request_id"] == s["r_aba"]]) == 1
    assert api.post(f"/v1/approvals/{mine[0]['id']}/approve", headers=api.sign_in(GRAB), json={}).status_code in (403, 404)
    out = api.post(f"/v1/approvals/{mine[0]['id']}/approve", headers=h, json={"text": "Hi ABA, any questions about our hackathon?"})
    assert out.status_code == 200, out.text
    r = api.sql("select nudges, last_nudge_at is not null as nudged from requests where id = %s", s["r_aba"])[0]
    assert r["nudges"] == 1 and r["nudged"]
    aba_email = api.sql("select p.email from profiles p join orgs o on o.id = p.org_id where o.name = 'ABA Bank' limit 1")
    if aba_email:
        aba = api.sign_in(aba_email[0]["email"])
        assert any("Follow-up from Mekong Youth Network" in n["text"] for n in api.get("/v1/notifications", headers=aba).json())
    assert api.post(f"/v1/approvals/{mine[0]['id']}/approve", headers=h, json={}).status_code == 404
    assert api.sql("select count(*) as n from activity where kind = 'follow_up_sent'")[0]["n"] == 1


def test_ai_calls_are_logged_with_who_and_what(api):
    rows = api.sql("select task, provider, ok, org_id, job_id from ai_calls")
    tasks = {r["task"] for r in rows}
    assert {"ScoreDraft", "Reasons"} <= tasks
    assert any(r["job_id"] for r in rows)                       # calls made by the worker are tagged with their job
    assert all(r["ok"] for r in rows)
    failed = api.sql("select count(*) as n from jobs where status = 'failed'")[0]["n"]
    assert failed == 0, api.sql("select kind, last_error from jobs where status = 'failed'")


def test_jobs_run_without_a_worker_through_tick_and_cron(api):
    """Vercel mode: no always-on worker. The app's tick and the daily cron run queued and scheduled jobs."""
    from app import config
    api.sql("delete from jobs")
    h = api.sign_in(SOKHA)
    assert api.post("/v1/jobs/tick").status_code == 401                     # signed-in people only
    out = api.post("/v1/jobs/tick", headers=h).json()
    assert out["ran"] >= 4 and out["waiting"] == 0                          # the schedule ran once: notifications, refunds, follow-ups, rematch…
    kinds = {r["kind"] for r in api.sql("select distinct kind from jobs where status = 'done'")}
    assert {"deliver_notifications", "refunds", "follow_up_scan", "rematch", "match_listing"} <= kinds
    again = api.post("/v1/jobs/tick", headers=h).json()
    assert again["ran"] == 0                                                 # nothing is due twice
    object.__setattr__(config.settings, "cron_secret", "s3cret")
    try:
        assert api.get("/cron/tick").status_code == 401
        assert api.get("/cron/tick", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    finally:
        object.__setattr__(config.settings, "cron_secret", "")


def test_vercel_finds_the_backend_entrypoint():
    """Vercel serves the FastAPI `app` from index.py at the top of the repo; its config must point there."""
    import json
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    cfg = json.loads((root / "vercel.json").read_text())
    assert "index.py" in cfg["functions"] and cfg["crons"][0]["path"] == "/cron/tick"
    import index
    app = index.app
    paths = {r.path for r in app.routes}
    assert {"/health", "/config", "/cron/tick", "/v1/jobs/tick"} <= paths and "/telegram/webhook" not in paths


def test_backend_answers_with_or_without_api_and_explains_404(api):
    assert api.get("/").json()["service"] == "RokSponsor backend"
    assert api.get("/api/health").json()["database"] is True       # same as /health
    assert api.get("/health").json()["database"] is True
    r = api.get("/nope")
    assert r.status_code == 404 and "Try /health" in r.json()["error"]


def test_google_sign_in_finishes_set_up(api):
    """Someone who signed in with Google has an account but no organization yet: /v1/me says so, and
    /v1/onboarding creates the organization, profile and welcome credits once."""
    from app import auth
    uid = "00000000-0000-4000-8000-00000000900d"
    api.sql("insert into auth.users (id, email) values (%s, 'neary@gmail.com') on conflict do nothing", uid)
    h = {"Authorization": "Bearer " + auth.dev_token(uid, "neary@gmail.com")}
    me = api.get("/v1/me", headers=h).json()
    assert me["needsOnboarding"] is True and me["email"] == "neary@gmail.com"
    assert api.get("/v1/requests", headers=h).status_code == 403           # nothing else works until set-up is done
    assert api.post("/v1/onboarding", headers=h, json={"role": "boss", "orgName": "X"}).status_code == 400
    assert api.post("/v1/onboarding", headers=h, json={"role": "organizer", "orgName": " "}).status_code == 400
    out = api.post("/v1/onboarding", headers=h, json={"role": "organizer", "orgName": "Kampot Arts Collective", "name": "Neary Sok"}).json()
    assert out["profile"]["role"] == "organizer" and out["org"]["name"] == "Kampot Arts Collective" and out["org"]["mark"] == "KA"
    assert api.get("/v1/wallet", headers=h).json()["fc"] == 30
    assert "needsOnboarding" not in api.get("/v1/me", headers=h).json()
    assert api.post("/v1/onboarding", headers=h, json={"role": "sponsor", "orgName": "Again"}).status_code == 409


def test_offers_both_say_yes_telegram_stop_confirm(api):
    """The design's offer loop: change the lines (a yes from whoever sent it), the other side's yes agrees it; Telegram
    write-in; stop politely; the report, then the sponsor confirms it. Every step tells the other side."""
    s = ids(api)
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    api.sql("update wallets set fc = 60 where org_id = (select org_id from profiles where email = %s)", SOKHA)
    api.sql("delete from requests where listing_id = %s", s["l_grab"])
    api.put(f"/v1/drafts/{s['boot']}/{s['l_grab']}", headers=h, json={"draft": {
        "tiers": [{"id": "a", "name": "Ask", "main": True, "items": [{"label": "Ride codes", "value": 600}], "returns": [{"label": "Logo", "value": 0}]}], "telegram": "@sokha_myn"}})
    rid = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_grab"]}).json()["id"]
    assert api.post(f"/v1/requests/{rid}/offer", headers=g, json={"items": []}).status_code == 400     # not talking yet
    api.post(f"/v1/requests/{rid}/talk", headers=g, json={"firstMessage": "Interested"})
    assert api.post(f"/v1/requests/{rid}/offer", headers=g, json={"items": []}).status_code == 400     # keep one line
    r = api.post(f"/v1/requests/{rid}/offer", headers=g, json={"items": [{"label": "Ride codes", "value": 450}], "words": "We can do 300 codes."}).json()
    assert r["status"] == "talking" and r["offer"]["by"] == "sponsor" and r["offer"]["total"] == 450 and r["offer"]["before"]["total"] == 600
    assert r["offer"]["yes"]["sponsor"] and not r["offer"]["yes"]["organizer"]
    assert any("changed the offer" in n["text"] for n in api.get("/v1/notifications", headers=h).json())
    r = api.post(f"/v1/requests/{rid}/telegram", headers=h, json={"items": [{"label": "Ride codes", "value": 500}], "words": "As agreed on Telegram"}).json()
    assert r["offer"]["source"] == "telegram" and r["offer"]["v"] == 2 and not r["offer"]["yes"]["sponsor"]
    assert r["history"][-1]["source"] == "telegram"
    r = api.post(f"/v1/requests/{rid}/yes", headers=g).json()
    assert r["status"] == "agreed" and r["items"][0]["value"] == 500
    assert any(n["text"].startswith("Agreed: ") for n in api.get("/v1/notifications", headers=g).json())
    assert api.post(f"/v1/requests/{rid}/confirm-report", headers=g).status_code == 400              # no report yet
    api.post(f"/v1/requests/{rid}/report", headers=h, json={"report": {"summary": "500 came.", "guests": 500}})
    assert api.post(f"/v1/requests/{rid}/confirm-report", headers=h).status_code == 400              # only the sponsor
    assert api.post(f"/v1/requests/{rid}/report-more", headers=g, json={"text": ""}).status_code == 400
    r = api.post(f"/v1/requests/{rid}/report-more", headers=g, json={"text": "Could you add a photo of the pick-up zone?"}).json()
    assert r["report"]["moreAsked"]["text"].startswith("Could you")
    r = api.post(f"/v1/requests/{rid}/report-again", headers=h, json={"report": {"summary": "500 came. Photo added.", "guests": 500, "proofs": [{"label": "Zone", "link": "https://example.com/p"}]}}).json()
    assert "moreAsked" not in r["report"] and r["report"]["summary"].endswith("Photo added.")
    r = api.post(f"/v1/requests/{rid}/confirm-report", headers=g).json()
    assert r["report"]["confirmedAt"] and r["history"][-1]["note"] == "Confirmed the report"
    # stop politely while talking: the organizer's stop is a withdrawal
    api.sql("delete from requests where id = %s", rid)
    api.put(f"/v1/drafts/{s['boot']}/{s['l_grab']}", headers=h, json={"draft": {"tiers": [{"id": "a", "main": True, "items": [{"label": "x", "value": 1}]}], "telegram": "@sokha_myn"}})
    rid = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_grab"]}).json()["id"]
    api.post(f"/v1/requests/{rid}/talk", headers=g, json={})
    r = api.post(f"/v1/requests/{rid}/stop", headers=h, json={"words": "We found another sponsor, thank you."}).json()
    assert r["status"] == "withdrawn" and r["history"][-1]["note"] == "We found another sponsor, thank you."


def test_withdraw_unopened_refunds_and_worker_reminds_then_returns(api):
    s = ids(api)
    h = api.sign_in(SOKHA)
    api.sql("update wallets set fc = 60 where org_id = (select org_id from profiles where email = %s)", SOKHA)
    api.sql("delete from requests where listing_id = %s", s["l_grab"])
    api.put(f"/v1/drafts/{s['boot']}/{s['l_grab']}", headers=h, json={"draft": {"tiers": [{"id": "a", "main": True, "items": [{"label": "x", "value": 1}]}], "telegram": "@sokha_myn"}})
    rid = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_grab"]}).json()["id"]
    fc = api.get("/v1/wallet", headers=h).json()["fc"]
    r = api.post(f"/v1/requests/{rid}/withdraw", headers=h).json()
    assert r["status"] == "withdrawn" and r["refunded"] and api.get("/v1/wallet", headers=h).json()["fc"] == fc + r["paid_fc"]
    from app import worker
    api.run_job = lambda kind: api.portal.call(getattr(worker, kind), {})
    # the worker: a reminder after 5 days, the request back after 14
    api.put(f"/v1/drafts/{s['boot']}/{s['l_grab']}", headers=h, json={"draft": {"tiers": [{"id": "a", "main": True, "items": [{"label": "x", "value": 1}]}], "telegram": "@sokha_myn"}})
    api.sql("delete from requests where listing_id = %s", s["l_grab"])
    rid = api.post("/v1/requests", headers=h, json={"eventId": s["boot"], "listingId": s["l_grab"]}).json()["id"]
    api.sql("update requests set created_at = now() - interval '6 days' where id = %s", rid)
    out = api.run_job("refunds")
    assert out["reminded"] >= 1 and out["returned"] == 0
    assert api.run_job("refunds")["reminded"] == 0                                                  # only once
    api.sql("update requests set created_at = now() - interval '15 days' where id = %s", rid)
    out = api.run_job("refunds")
    assert out["returned"] >= 1
    assert any(n["text"].startswith("You have your request to") for n in api.get("/v1/notifications", headers=h).json())


def test_payments_test_mode_credits_and_plan(api):
    """Buying requests and a plan: the price is worked out on the server, the test buttons stand in for the bank,
    a paid payment adds credits (or starts the plan) once, and gets a receipt number."""
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    assert api.get("/v1/payments/price?n=12").json()["price"] == 10
    assert api.get("/v1/payments/price?n=1").json()["price"] == 1.5
    assert api.get("/v1/payments/price?n=7").json()["price"] == 8     # a pack of 5 and 2 more
    assert api.get("/v1/payments/price?n=0").status_code == 400
    fc = api.get("/v1/wallet", headers=h).json()["fc"]
    p = api.post("/v1/payments", headers=h, json={"n": 12, "way": "khqr", "amount": 0.01}).json()
    assert p["amount"] == 10 and p["status"] == "pending" and p["expiresAt"] and p["test"]
    assert api.post("/v1/payments", headers=g, json={"n": 12}).status_code == 400          # sponsors don't buy requests
    assert api.get(f"/v1/payments/{p['id']}", headers=g).status_code == 404               # not yours
    q = api.post(f"/v1/payments/{p['id']}/test", headers=h, json={"ok": True}).json()
    assert q["status"] == "paid" and q["receipt"].startswith("RS-")
    assert api.get("/v1/wallet", headers=h).json()["fc"] == fc + 120
    api.post(f"/v1/payments/{p['id']}/test", headers=h, json={"ok": True})                 # twice: still once
    assert api.get("/v1/wallet", headers=h).json()["fc"] == fc + 120
    bad = api.post("/v1/payments", headers=h, json={"n": 1, "way": "card"}).json()
    assert api.post(f"/v1/payments/{bad['id']}/test", headers=h, json={"ok": False}).json()["status"] == "failed"
    pl = api.post("/v1/payments", headers=g, json={"what": "plan", "plan": "starter", "way": "card"}).json()
    assert pl["amount"] == 39
    api.post(f"/v1/payments/{pl['id']}/test", headers=g, json={"ok": True})
    b = api.get("/v1/billing", headers=g).json()
    assert b["plan"] == "starter" and b["invoices"][0]["amount"] in (39, "39.00", 39.0)
    assert api.post("/v1/payments/webhook", json={"paymentId": pl["id"], "status": "paid"}).status_code == 401



def test_team_invite_change_and_remove(api):
    h = api.sign_in(GRAB)
    api.sql("update billing set plan = 'professional' where org_id = (select org_id from profiles where email = %s)", GRAB)
    o = api.post("/v1/org/team", headers=h, json={"email": "New.Mate@Example.com", "role": "Only look"})
    assert o.status_code == 200, o.text
    assert any(m.get("email") == "new.mate@example.com" and m.get("wait") for m in o.json()["team"])
    assert api.post("/v1/org/team", headers=h, json={"email": "new.mate@example.com"}).status_code == 400
    o = api.patch("/v1/org/team", headers=h, json={"email": "new.mate@example.com", "role": "Say yes or no"}).json()
    assert [m for m in o["team"] if m.get("email") == "new.mate@example.com"][0]["role"] == "Say yes or no"
    o = api.patch("/v1/org/team", headers=h, json={"email": "new.mate@example.com", "remove": True}).json()
    assert not any(m.get("email") == "new.mate@example.com" for m in o["team"])


def test_organizer_turns_down_an_invite_and_takes_it_back(api):
    grab = api.sign_in(GRAB)
    ev = api.sql("select e.id from events e join orgs o on o.id = e.org_id join profiles p on p.org_id = o.id where p.email = %s and e.listed limit 1", SOKHA)[0]["id"]
    api.sql("delete from invites where event_id = %s and sponsor_org_id = (select org_id from profiles where email = %s)", ev, GRAB)
    assert api.post("/v1/invites", headers=grab, json={"eventId": ev}).status_code == 200
    sokha = api.sign_in(SOKHA)
    inv = [i for i in api.get("/v1/invites", headers=sokha).json() if i["event_id"] == ev and not i["declined_at"]][0]
    assert api.post(f"/v1/invites/{inv['id']}/answer", headers=grab, json={"no": True}).status_code == 403
    assert api.post(f"/v1/invites/{inv['id']}/answer", headers=sokha, json={"no": True}).status_code == 200
    assert [i for i in api.get("/v1/invites", headers=sokha).json() if i["id"] == inv["id"]][0]["declined_at"]
    assert api.post(f"/v1/invites/{inv['id']}/answer", headers=sokha, json={"no": False}).status_code == 200
    assert not [i for i in api.get("/v1/invites", headers=sokha).json() if i["id"] == inv["id"]][0]["declined_at"]


def test_event_moves_then_is_cancelled(api):
    row = api.sql("""select r.id, r.event_id, (select email from profiles where org_id = r.org_id and demo limit 1) as org_mail,
                            (select email from profiles where org_id = r.sponsor_org_id and demo limit 1) as sp_mail
                     from requests r where r.status = 'agreed' order by r.created_at limit 1""")[0]
    rid, ev = row["id"], row["event_id"]
    h, g = api.sign_in(row["org_mail"]), api.sign_in(row["sp_mail"])
    assert api.post(f"/v1/requests/{rid}/event-changed", headers=g, json={"kind": "moved", "start": "2027-04-03"}).status_code == 403
    r = api.post(f"/v1/requests/{rid}/event-changed", headers=h, json={"kind": "moved", "start": "2027-04-03", "words": "The park is closed."}).json()
    assert r["change"]["kind"] == "moved" and r["change"]["now"]["start"] == "2027-04-03" and r["status"] == "agreed"
    assert str(api.sql("select start_date from events where id = %s", ev)[0]["start_date"]) == "2027-04-03"
    r = api.post(f"/v1/requests/{rid}/new-date", headers=g, json={"ok": True}).json()
    assert r["change"]["answer"] == "yes" and r["status"] == "agreed"
    assert api.post(f"/v1/requests/{rid}/new-date", headers=g, json={"ok": False}).status_code == 400    # already answered
    r = api.post(f"/v1/requests/{rid}/event-changed", headers=h, json={"kind": "off", "words": "The venue lost its permit."}).json()
    assert r["status"] == "cancelled" and r["change"]["kind"] == "off"
