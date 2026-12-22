"""The Python rules give exactly the same answers as public/js/lib/fit.js for every demo event × listing pair.
(The JS results are produced by tests/fit_parity.mjs and compared here.)"""
from __future__ import annotations

import json
import pathlib
import subprocess
from datetime import date

from conftest import SEED

from app import rules

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_fit_parity_with_frontend():
    js = subprocess.run(["node", str(ROOT / "tests/fit_parity.mjs")], capture_output=True, text=True, check=True, cwd=ROOT)
    expected = json.loads(js.stdout)
    today = date.fromisoformat(expected["today"])
    lst = {l["id"]: l for l in SEED["listings"]}
    for ev in SEED["events"]:
        for l in SEED["listings"]:
            e = rules.evaluate(ev, l, today=today)
            want = expected["pairs"][f"{ev['id']}|{l['id']}"]
            got = {"band": e["band"], "meets": e["meets"], "total": e["total"], "needMatch": e["needMatch"], "evidence": [r["evidence"] for r in e["rows"]]}
            assert got == want, (ev["id"], l["id"])
    for r in SEED["requests"]:
        ev = next(e for e in SEED["events"] if e["id"] == r["eventId"])
        e = rules.evaluate(ev, lst[r["listingId"]], r, today=today)
        want = expected["requests"][r["id"]]
        assert {"band": e["band"], "meets": e["meets"], "total": e["total"], "evidence": [x["evidence"] for x in e["rows"]]} == want, r["id"]


def test_weights_total_100():
    for w in ([1, 1, 1], [35, 25, 20, 10, 10], [0, 0], [3, 2, 2], [99.5, 0.25, 0.25]):
        assert sum(rules.normalise_weights(w)) == 100


def test_quote_checks():
    assert rules.quote_found("the hall closes at midnight", "The hall CLOSES at midnight, on day one.")
    assert not rules.quote_found("free laptops for every team", "Rides home for students after midnight")
    assert rules.invents_numbers("We give 10,000 codes", ["600 codes"]) and not rules.invents_numbers("We give 600 codes", ["600"])


def test_rule_from_text():
    assert rules.rule_from_text("500+ guests") == {"kind": "minGuests", "value": 500}
    assert rules.rule_from_text("21 days' notice") == {"kind": "notice", "value": 21}
    assert rules.rule_from_text("$2,500 or less in total") == {"kind": "maxTotal", "value": 2500}
    assert rules.rule_from_text("Only in Phnom Penh or Siem Reap") == {"kind": "city", "value": ["Phnom Penh", "Siem Reap"]}
    assert rules.rule_from_text("Alcohol-free") is None
