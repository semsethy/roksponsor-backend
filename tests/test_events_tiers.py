"""Packages and ideas read from a proposal, packages in requests, deleting events, and undoing "Not a fit"."""
from __future__ import annotations

import pytest

from app import llm, rules
from app.schemas import EventExtraction, TiersDraft
from conftest import FakeData, make_docx, make_pdf

SOKHA, DARA, GRAB = "sokha@demo.roksponsor.app", "dara@demo.roksponsor.app", "grab@demo.roksponsor.app"

PAGES = ["National Debate Open 2027\nSponsorship proposal for a student debate event in Phnom Penh.",
         "Dates: 20 March 2027. We expect 300 participants.\n40 trained judges from 9 universities score every round.",
         "Sponsorship packages\nGold sponsor: $1,500\n- Logo on the backdrop and banners\n- Announcement post\nSilver sponsor: $700\n- Announcement post\nCommunity partner (price on request)\n- Thank-you on stage"]


def extraction(**more):
    blank = {"value": ""}
    return {"is_event_proposal": True, "name": {"value": "National Debate Open 2027", "page": 1, "quote": "National Debate Open 2027"},
            **{k: blank for k in ("type", "city", "venue", "start_date", "end_date", "audience", "age", "description")}, "guests": {}, "guests_last": {},
            "packages": [{"name": "Gold sponsor", "price": 1500, "benefits": ["Logo on the backdrop and banners", "Announcement post", "A 5,000 person livestream"], "page": 1, "quote": "Gold sponsor: $1,500"},
                         {"name": "Silver sponsor", "price": 999, "benefits": ["Announcement post"], "page": 3, "quote": "Silver sponsor"},
                         {"name": "Community partner", "price": None, "benefits": ["Thank-you on stage"], "page": 3, "quote": "Community partner"},
                         {"name": "Platinum sponsor", "price": 1500, "benefits": ["Everything"], "page": 3, "quote": "Platinum sponsor"}],
            "ideas": [{"section": "event", "title": "Judges", "value": "40 trained judges", "page": 1, "quote": "40 trained judges from 9 universities"},
                      {"section": "who", "title": "Livestream viewers", "value": "3,000 last year", "page": 2, "quote": "3,000 people watched online"},
                      {"section": "who", "title": "Partner schools", "value": "25 universities", "page": 2, "quote": "judges from 9 universities score"},
                      {"section": "bogus", "title": "X", "value": "", "page": 1, "quote": "National Debate Open 2027"}], **more}


def use(answers):
    llm.set_fake(lambda schema, task, context: answers[schema])


def process(client, name, data):
    client.state["data"] = FakeData(files={f"o-myn/{name}": data})
    r = client.post("/v1/proposals/process", json={"file_path": f"o-myn/{name}"})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- reading the proposal ----------
def test_packages_come_from_the_file(client):
    use({EventExtraction: extraction()})
    out = process(client, "p.pdf", make_pdf(PAGES))
    p = out["packages"]
    assert [x["name"] for x in p] == ["Gold sponsor", "Silver sponsor", "Community partner"]      # Platinum was invented
    assert [x["price"] for x in p] == [1500, None, None]                                         # so was $999
    assert p[0]["source"]["page"] == 3                                                          # the real page, not the model's
    assert p[0]["benefits"] == ["Logo on the backdrop and banners", "Announcement post"]          # an invented number is dropped


def test_ideas_need_real_words_from_the_file(client):
    use({EventExtraction: extraction()})
    ideas = process(client, "p.pdf", make_pdf(PAGES))["ideas"]
    assert [(i["title"], i["value"], i["page"], i["section"]) for i in ideas] == [("Judges", "40 trained judges", 2, "event")]


def test_word_files_never_claim_a_page(client):
    use({EventExtraction: extraction(needs=[{"label": "Announcement post", "page": 1, "quote": "Announcement post"}])})
    out = process(client, "p.docx", make_docx("\n".join(PAGES)))
    assert out["pages"] is None and out["ideas"] and all(i["page"] is None for i in out["ideas"])
    assert all("source" not in x for x in out["packages"]) and len(out["packages"]) == 3
    assert all(f["sourcePage"] is None for f in out["fields"]) and all(n["source"] is None for f in out["fields"] if f["key"] == "needs" for n in f["value"])


# ---------- packages as an ask ----------
LISTING = {"gives": [{"id": "g1", "label": "Ride codes", "unitValue": 1.5, "maxQty": 1000}, {"id": "g2", "label": "Cash", "category": "cash", "max": 1000}],
           "wants": [{"id": "w1", "label": "Announcement post on social media", "starred": True}, {"id": "w2", "label": "Logo on the backdrop and banners", "starred": True}],
           "requirements": [{"rule": {"kind": "maxTotal", "value": 1000}}]}
PACK = rules.clean_packages([{"name": "Gold", "price": 1500, "benefits": ["Logo on the backdrop and banners", "Logo"]}, {"name": "Silver", "price": 700, "benefits": ["Announcement post"]}, {"name": "Friend", "benefits": ["Thank-you"]}])


def test_package_prices_and_benefits_stay_the_organizers():
    raw = [{"name": "gold", "items": [{"giveId": "g1", "qty": 900}, {"giveId": "g2", "value": 9999}, {"giveId": "nope", "value": 5}], "returns": [{"wantId": "w1"}]},
           {"name": "Silver", "items": [{"giveId": "g1", "qty": 200}]}]
    t = rules.tiers_from_packages(PACK, raw, LISTING, {})
    assert [x["name"] for x in t] == ["Gold", "Silver", "Friend"] and [rules.tier_total(x) for x in t] == [1500, 700, 0]
    assert [r["label"] for r in t[0]["returns"]] == ["Logo on the backdrop and banners", "Logo"]
    assert [r["wantId"] for r in t[0]["returns"]] == ["w2", None] and t[1]["returns"][0]["wantId"] == "w1"
    assert [x["main"] for x in t] == [False, True, False]                                         # the largest within $1,000
    assert t[1]["items"][0]["value"] == 300 and t[1]["items"][1]["giveId"] is None and t[1]["items"][1]["value"] == 400
    small = {**LISTING, "requirements": [{"rule": {"kind": "maxTotal", "value": 100}}]}
    assert next(x for x in rules.tiers_from_packages(PACK[:2], [], small, {}) if x["main"])["name"] == "Silver"   # none fits: the cheapest


def test_packages_are_cleaned():
    p = rules.clean_packages([{"name": " Gold ", "price": "$1,000", "benefits": ["a", "a", ""]}, {"name": ""}, "x", *[{"id": "p1", "name": f"P{i}", "price": -5} for i in range(9)]])
    assert len(p) == 5 and p[0] == {"id": "p1", "name": "Gold", "price": 1000, "benefits": ["a"]} and p[1]["price"] is None
    assert len({x["id"] for x in p}) == 5 and rules.clean_packages(None) == []


def test_suggest_uses_the_events_packages(client):
    class WithPackages(FakeData):
        async def get_event(self, event_id):
            return {**await super().get_event(event_id), "tiers": PACK}
    client.state["data"] = WithPackages()
    use({TiersDraft: {"tiers": [{"name": "Gold", "main": True, "items": [{"giveId": "g-grab-codes", "qty": 400}]}], "reason": "They need rides."}})
    out = client.post("/v1/requests/suggest-tiers", json={"event_id": "e-myh27", "listing_id": "l-grab"}).json()
    assert [(t["name"], rules.tier_total(t)) for t in out["tiers"]] == [("Gold", 1500), ("Silver", 700), ("Friend", 0)]
    assert sum(t["main"] for t in out["tiers"]) == 1


# ---------- on a real database ----------
def new_event(api, h, name, **more):
    r = api.post("/v1/events", headers=h, json={"name": name, "start": "2031-05-01", "telegram": "sokha_myn", "city": "Phnom Penh", "guests": 300, **more})
    assert r.status_code == 200, r.text
    return r.json()


def listing_id(api, name):
    return api.sql("select l.id from listings l join orgs o on o.id = l.org_id where o.name = %s", name)[0]["id"]


def ask(api, h, ev, lid, n=1):
    api.sql("update wallets set fc = 500 where org_id = (select org_id from events where id = %s)", ev)
    tiers = [{"id": f"p{i}", "name": f"P{i}", "main": i == n - 1, "items": [{"label": "Cash", "value": 100 * (i + 1)}], "returns": [{"label": "Logo"}]} for i in range(n)]
    api.put(f"/v1/drafts/{ev}/{lid}", headers=h, json={"draft": {"tiers": tiers, "telegram": "sokha_myn"}}).raise_for_status()
    return api.post("/v1/requests", headers=h, json={"eventId": ev, "listingId": lid})


def test_a_new_event_shows_to_sponsors_and_a_past_one_does_not(api):
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    new, old = new_event(api, h, "Future open"), new_event(api, h, "Old edition", start="2024-05-01")
    seen = {e["id"] for e in api.get("/v1/events/open", headers=g).json()}
    assert new["id"] in seen and old["id"] not in seen
    assert old["id"] in {e["id"] for e in api.get("/v1/events/mine", headers=h).json()}


def test_saving_without_packages_keeps_them(api):
    h = api.sign_in(SOKHA)
    ev = new_event(api, h, "Keeps packages", tiers=PACK)
    assert [t["name"] for t in ev["tiers"]] == ["Gold", "Silver", "Friend"]
    base = {"id": ev["id"], "name": ev["name"], "start": "2031-05-01"}
    assert len(api.post("/v1/events", headers=h, json=base).json()["tiers"]) == 3                 # an old open tab
    assert api.post("/v1/events", headers=h, json={**base, "tiers": []}).json()["tiers"] == []    # taken out on purpose
    assert "tiers" not in api.get(f"/v1/events/{ev['id']}").json()                               # visitors don't see prices


def test_delete_event_without_requests(api):
    h = api.sign_in(SOKHA)
    ev = new_event(api, h, "Never sent")["id"]
    api.put(f"/v1/drafts/{ev}/{listing_id(api, 'Lucky Market')}", headers=h, json={"draft": {"tiers": []}}).raise_for_status()
    assert api.delete(f"/v1/events/{ev}").status_code == 401
    assert api.delete(f"/v1/events/{ev}", headers=api.sign_in(DARA)).status_code == 404            # not hers
    assert api.delete(f"/v1/events/{ev}", headers=api.sign_in(GRAB)).status_code == 403
    assert api.delete(f"/v1/events/{ev}", headers=h).json() == {"deleted": True, "kept": 0}
    assert not api.sql("select 1 from events where id = %s", ev) and not api.sql("select 1 from request_drafts where event_id = %s", ev)
    assert api.delete(f"/v1/events/{ev}", headers=h).status_code == 404


def test_delete_event_is_blocked_then_keeps_the_sponsors_history(api):
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    lid, ev = listing_id(api, "Grab Cambodia"), new_event(api, h, "Has a request")["id"]
    rid = ask(api, h, ev, lid).json()["id"]
    r = api.delete(f"/v1/events/{ev}", headers=h)
    assert r.status_code == 409 and "Grab Cambodia" in r.json()["error"]
    api.post(f"/v1/requests/{rid}/open", headers=g)
    api.post(f"/v1/requests/{rid}/decline", headers=g, json={"text": "No budget."})
    assert api.delete(f"/v1/events/{ev}", headers=h).json() == {"deleted": True, "kept": 1}
    assert ev not in {e["id"] for e in api.get("/v1/events/mine", headers=h).json()} | {e["id"] for e in api.get("/v1/events/open", headers=g).json()}
    assert api.get(f"/v1/requests/{rid}", headers=g).json()["event"]["name"] == "Has a request"
    assert api.post(f"/v1/requests/{rid}/reopen", headers=g).status_code == 400
    assert api.put(f"/v1/drafts/{ev}/{listing_id(api, 'Lucky Market')}", headers=h, json={"draft": {}}).status_code == 400
    assert api.post("/v1/events", headers=h, json={"id": ev, "name": "Back?"}).status_code == 404
    assert api.post("/v1/invites", headers=g, json={"eventId": ev}).status_code == 400


def test_an_ignored_request_does_not_block_deleting(api):
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    ev = new_event(api, h, "Ignored")["id"]
    rid = ask(api, h, ev, listing_id(api, "Grab Cambodia")).json()["id"]
    api.sql("update requests set returned_at = now() where id = %s", rid)
    assert api.delete(f"/v1/events/{ev}", headers=h).json()["kept"] == 1
    assert api.get(f"/v1/requests/{rid}", headers=g).json()["status"] == "withdrawn"


def test_five_packages_go_out_and_six_do_not(api):
    h = api.sign_in(SOKHA)
    lid = listing_id(api, "Grab Cambodia")
    r = ask(api, h, new_event(api, h, "Five")["id"], lid, 5)
    assert r.status_code == 200 and len(r.json()["tiers"]) == 5 and [t["main"] for t in r.json()["tiers"]].count(True) == 1
    assert r.json()["items"][0]["value"] == 500                                                   # the highlighted one is the ask
    r = ask(api, h, new_event(api, h, "Six")["id"], lid, 6)
    assert r.status_code == 400 and "at most 5" in r.json()["error"]


@pytest.mark.parametrize("days,started,ok", [(6, False, True), (8, False, False), (1, True, False)])
def test_undo_not_a_fit(api, days, started, ok):
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    ev = new_event(api, h, f"Undo {days} {started}")["id"]
    rid = ask(api, h, ev, listing_id(api, "Grab Cambodia")).json()["id"]
    api.post(f"/v1/requests/{rid}/open", headers=g)
    api.post(f"/v1/requests/{rid}/decline", headers=g, json={"text": "No budget."})
    api.sql("update request_status_history set at = now() - make_interval(days => %s) where request_id = %s and to_status = 'not_a_fit'", days, rid)
    if started:
        api.sql("update events set start_date = current_date where id = %s", ev)
    assert api.post(f"/v1/requests/{rid}/reopen", headers=h).status_code == 403                    # only the sponsor
    assert api.post(f"/v1/requests/{rid}/reopen", headers=api.sign_in("lucky@demo.roksponsor.app")).status_code == 404
    r = api.post(f"/v1/requests/{rid}/reopen", headers=g)
    if not ok:
        assert r.status_code == 400 and api.get(f"/v1/requests/{rid}", headers=g).json()["status"] == "not_a_fit"
        return
    assert r.json()["status"] == "opened" and r.json()["decline"] is None and (r.json()["history"][-1]["from_status"], r.json()["history"][-1]["to_status"]) == ("not_a_fit", "opened")
    note = api.sql("select text, email from notifications where href = %s order by id desc limit 1", f"#/requests/{rid}")[0]
    assert "again" in note["text"] and note["email"]
    assert api.post(f"/v1/requests/{rid}/reopen", headers=g).status_code == 400                    # nothing left to undo
    assert api.post(f"/v1/requests/{rid}/talk", headers=g, json={"firstMessage": "Hi"}).status_code == 200


def test_stopping_a_talk_stays_final(api):
    h, g = api.sign_in(SOKHA), api.sign_in(GRAB)
    rid = ask(api, h, new_event(api, h, "Stopped")["id"], listing_id(api, "Grab Cambodia")).json()["id"]
    api.post(f"/v1/requests/{rid}/talk", headers=g, json={"firstMessage": "Hi"})
    assert api.post(f"/v1/requests/{rid}/stop", headers=g, json={"words": "Sorry"}).json()["status"] == "not_a_fit"
    assert api.post(f"/v1/requests/{rid}/reopen", headers=g).status_code == 400
