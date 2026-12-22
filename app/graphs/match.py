"""LangGraph: rank sponsors for an event (Find sponsors) or events for a listing (Find events).

    load ──► check (code) ──► explain (AI, typed) ──► rank (code) ──► END

The order and the fit band come from code (rules.evaluate, the same as fit.js), so AI can't move a sponsor up the
list or call a weak match strong. AI only writes the one-line reason, and a reason that contradicts the checks or
invents numbers is replaced by the code's own wording.
"""
from __future__ import annotations

import json
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from .. import llm, rules
from ..schemas import Reasons

MAX_EXPLAIN = 20


class State(TypedDict, total=False):
    data: Any
    mode: str          # "listings" (for an event) | "events" (for a listing)
    target_id: str
    target: dict
    candidates: list[dict]
    checked: list[dict]
    reasons: dict
    result: list


async def load(s: State) -> State:
    d = s["data"]
    if s["mode"] == "listings":
        ev = await d.get_event(s["target_id"])
        cands = [l for l in await d.published_listings() if l.get("orgId") != ev.get("orgId")]
        return {"target": ev, "candidates": cands}
    listing = await d.get_listing(s["target_id"])
    return {"target": listing, "candidates": await d.open_events()}


def _pair(s: State, c: dict) -> tuple[dict, dict]:
    return (s["target"], c) if s["mode"] == "listings" else (c, s["target"])


def code_reason(ev: dict, listing: dict, e: dict, mode: str) -> str:
    sp = listing["org"].get("short") or listing["org"].get("name") or "This sponsor"
    g = rules.matched_gives(ev, listing)
    q = rules.quote_for(ev, "|".join(x["match"] for x in g)) if g else ""
    miss = [rules.lc_first(m["req"]["label"]) for m in e["misses"]]
    if mode == "listings":
        if not g:
            return f"{sp} backs {rules.lc_first(listing.get('title') or 'events like yours')}. Your event doesn't clearly need what they give, so ask only if you have a good reason."
        starred = [w for w in listing.get("wants") or [] if w.get("starred")]
        can = sum(1 for w in starred if w.get("match") and rules._re(w["match"]) and any(rules._re(w["match"]).search(o) for o in ev.get("offers") or []))
        tail = f", and you can offer {'all ' + str(len(starred)) if can == len(starred) else f'{can} of {len(starred)}'} things they want most" if starred else ""
        return f"Your {'proposal' if ev.get('proposal') else 'event'} says {('“' + rules.lc_first(q) + '”') if q else 'you need what they offer'}. {sp} gives {rules.join_and([rules.lc_first(x['label']) for x in g])}{tail}."
    if not g:
        return "They don't clearly need what you give." + (f" It also misses {rules.join_and(miss)}." if miss else "")
    return f"{('“' + q + '”') if q else 'They need what you give'}: {sp} gives {rules.join_and([rules.lc_first(x['label']) for x in g])}." + (f" It misses {rules.join_and(miss)}, so a smaller package may suit." if miss else "")


async def check(s: State) -> State:
    out = []
    for c in s["candidates"]:
        ev, listing = _pair(s, c)
        e = rules.evaluate(ev, listing)
        out.append({"id": c["id"], "ev": ev, "listing": listing, "e": e, "score": rules.rank_score(e)})
    out.sort(key=lambda x: -x["score"])
    return {"checked": out}


async def explain(s: State) -> State:
    top = s["checked"][:MAX_EXPLAIN]
    if not top:
        return {"reasons": {}}
    def brief(x):
        ev, l, e = x["ev"], x["listing"], x["e"]
        return {"id": x["id"], "sponsor": l["org"].get("name"), "gives": [g.get("label") for g in l.get("gives") or []],
                "wants_most": [w.get("label") for w in l.get("wants") or [] if w.get("starred")],
                "event": ev.get("name"), "event_description": ev.get("description"), "event_needs": [n.get("label") for n in ev.get("needs") or [] if n.get("on") is not False],
                "event_offers": ev.get("offers"), "checks_by_code": [{"requirement": r["req"].get("label"), "ok": r["ok"], "evidence": r["evidence"]} for r in e["rows"]],
                "fit_by_code": e["band"]}
    side = "organizer looking for sponsors" if s["mode"] == "listings" else "sponsor looking for events"
    task = (f"For a {side}, write one reason per match (1–2 sentences, under 45 words) saying why it fits or doesn't. "
            "Quote the event's own words in “curly quotes” where you can. Agree with checks_by_code and fit_by_code; don't add facts. "
            "Return one reason for every id.")
    try:
        out = await llm.ask(Reasons, task, "<matches>\n" + json.dumps([brief(x) for x in top], ensure_ascii=False) + "\n</matches>")
    except Exception:  # no AI right now: the code writes every reason (rank() below)
        return {"reasons": {}}
    return {"reasons": {r.id: r.reason.strip() for r in out.reasons}}


def _contradicts(reason: str, e: dict) -> bool:
    r = reason.lower()
    return (e["band"] != "Strong" and any(w in r for w in ("perfect fit", "strong fit", "meets every", "meets all"))) or \
           (e["band"] == "Strong" and any(w in r for w in ("doesn't fit", "poor fit", "weak fit", "not a fit")))


async def rank(s: State) -> State:
    out = []
    for x in s["checked"]:
        ev, l, e = x["ev"], x["listing"], x["e"]
        ai = s.get("reasons", {}).get(x["id"], "")
        material = [ev.get("description"), json.dumps(ev.get("needs")), json.dumps(ev.get("offers")), json.dumps(l.get("gives")), json.dumps(l.get("requirements")),
                    ev.get("guests"), " ".join(r["evidence"] for r in e["rows"])]
        good = ai and len(ai) <= 400 and not _contradicts(ai, e) and not rules.invents_numbers(ai, material)
        out.append({"id": x["id"], "band": e["band"], "meets": e["meets"], "total": e["total"], "score": round(x["score"], 1),
                    "reason": ai if good else code_reason(ev, l, e, s["mode"])})
    return {"result": out}


def build():
    g = StateGraph(State)
    for name, fn in (("load", load), ("check", check), ("explain", explain), ("rank", rank)):
        g.add_node(name, fn)
    g.set_entry_point("load")
    g.add_edge("load", "check")
    g.add_edge("check", "explain")
    g.add_edge("explain", "rank")
    g.add_edge("rank", END)
    return g.compile()


graph = build()


async def rank_listings(data, event_id: str) -> list:
    return (await graph.ainvoke({"data": data, "mode": "listings", "target_id": event_id}))["result"]


async def rank_events(data, listing_id: str) -> list:
    return (await graph.ainvoke({"data": data, "mode": "events", "target_id": listing_id}))["result"]
