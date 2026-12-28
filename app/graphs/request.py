"""LangGraph: everything about one request.

suggest tiers:  load ──► draft (AI) ──► enforce (code: only real gives, within limits, one main, a tier that fits)
score:          load ──► check (code) ──► rate (AI) ──► combine (code: points, total, band, recommendation)
text drafts:    load ──► write (AI) ──► guard (code: no invented numbers, length; falls back to a plain template)
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Callable, TypedDict

from langgraph.graph import END, StateGraph

from .. import llm, rules
from ..schemas import ScoreDraft, TextDraft, TiersDraft


def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


def event_block(ev: dict) -> str:
    keep = {k: ev.get(k) for k in ("name", "type", "city", "venue", "start", "end", "guests", "guestsLast", "audience", "age", "description", "offers")}
    keep["needs"] = [n.get("label") for n in ev.get("needs") or [] if n.get("on") is not False]
    if ev.get("tiers"):
        keep["packages"] = [{"name": p.get("name"), "price": rules.money_in(p["price"], p.get("currency")) if p.get("price") else None,
                             "inKind": p.get("kind") == "in_kind", "addOn": bool(p.get("addon")),
                             "placesLeft": rules.places_left(p, ev.get("taken")), "benefits": [rules.benefit_text(b) for b in p.get("benefits") or []]}
                            for p in ev["tiers"] if rules.places_left(p, ev.get("taken")) != 0]
        if ev.get("packageNote"):
            keep["packageNote"] = ev["packageNote"]
    keep["organizer"] = (ev.get("org") or {}).get("name")
    return f"<event>\n{_j(keep)}\n</event>"


def listing_block(l: dict) -> str:
    keep = {"sponsor": l["org"].get("name"), "title": l.get("title"), "about": l.get("about"), "objective": l.get("objective"),
            "gives": [{k: g.get(k) for k in ("id", "category", "label", "detail", "unitValue", "maxQty", "max", "value")} for g in l.get("gives") or []],
            "wants": [{k: w.get(k) for k in ("id", "label", "starred")} for w in l.get("wants") or []],
            "requirements": [r.get("label") for r in l.get("requirements") or []],
            "named_tiers": l.get("tiers")}
    return f"<listing>\n{_j(keep)}\n</listing>"


# ====================== tiers ======================
class TierState(TypedDict, total=False):
    data: Any
    event_id: str
    listing_id: str
    event: dict
    listing: dict
    draft: TiersDraft
    result: dict


async def t_load(s: TierState) -> TierState:
    return {"event": await s["data"].get_event(s["event_id"]), "listing": await s["data"].get_listing(s["listing_id"])}


async def t_draft(s: TierState) -> TierState:
    l = s["listing"]
    limit = next((r["rule"]["value"] for r in l.get("requirements") or [] if (r.get("rule") or {}).get("kind") == "maxTotal"), None)
    task = ("Suggest 1–3 sponsorship tiers this organizer could ask this sponsor for. Tier 1 (main) is the full ask; the others are cheaper "
            "ways for the sponsor to say yes. Use only the sponsor's gives (by giveId) and wants (by wantId). Pick gives that answer the event's needs. "
            "For countable gives set qty (think about the number of guests); for others set value in US dollars. "
            + (f"The sponsor gives at most ${limit} per event in total: at least one tier must fit. " if limit else "")
            + "Name tiers in 1–3 plain words (use the sponsor's own tier names when they fit). In return, offer what the sponsor wants most when the event can offer it.")
    if s["event"].get("tiers"):
        task = ("The event has its own sponsorship packages, each with a price. For each package return one tier with exactly the same name, and choose "
                "which of this sponsor's gives (by giveId) could pay for it, adding up to about its price and never more. Prefer gives that answer the "
                "event's needs. For countable gives set qty (think about the number of guests); for others set value in US dollars. Leave returns empty: "
                "the packages already say what the sponsor gets. In the reason, say why this event suits this sponsor.")
    return {"draft": await llm.ask(TiersDraft, task, event_block(s["event"]) + "\n" + listing_block(l))}


def fallback_tiers(ev: dict, l: dict) -> list[dict]:
    """Code-only package, like the mock: matched gives (or the first), sized to the guests."""
    gives = rules.matched_gives(ev, l) or (l.get("gives") or [])[:1]
    items = []
    for g in gives:
        if g.get("unitValue"):
            items.append({"giveId": g["id"], "qty": max(50, round((rules.num(ev.get("guests")) or rules.num(g.get("maxQty")) / 2) / 50) * 50)})
        else:
            items.append({"giveId": g["id"], "value": rules.num(g.get("value")) or rules.num(g.get("max")) * 0.9})
    returns = [{"wantId": w["id"], "qty": 1} for w in l.get("wants") or [] if w.get("starred")]
    return [{"name": (l.get("tiers") or [{}])[0].get("name") or "Partner", "main": True, "items": items, "returns": returns}]


async def t_enforce(s: TierState) -> TierState:
    ev, l = s["event"], s["listing"]
    d = s.get("draft")
    raw, used_fallback = [t.model_dump() for t in d.tiers] if d else [], False
    if ev.get("tiers"):          # the event's own packages: AI only filled in how this sponsor could pay for each
        if not any(t.get("items") for t in raw):
            raw = [{**fallback_tiers(ev, l)[0], "name": p["name"]} for p in ev["tiers"]]
        tiers = rules.tiers_from_packages(ev["tiers"], raw, l, ev, ev.get("taken"))
    else:
        tiers = rules.enforce_tiers(raw, l, ev)
    if not tiers:
        tiers = rules.enforce_tiers(fallback_tiers(ev, l), l, ev)
        used_fallback = True
    sp = l["org"].get("short") or l["org"].get("name")
    reason = (d.reason.strip() if d else "")
    material = [ev.get("description"), _j(ev.get("needs")), _j(l.get("gives")), _j(tiers), ev.get("guests")]
    if used_fallback or not reason or len(reason) > 500 or rules.invents_numbers(reason, material):
        g = rules.matched_gives(ev, l)
        q = rules.quote_for(ev, "|".join(x["match"] for x in g)) if g else ""
        reason = (f"Your proposal says {rules.lc_first(q)}, and " if q else "") + f"{sp} gives {rules.join_and([rules.lc_first(x['label']) for x in (g or l.get('gives') or [])[:3]])}."
        if len(tiers) > 1 and not ev.get("tiers"):
            reason += f" The “{tiers[1]['name']}” tier gives {sp} a cheaper way to say yes."
    if not reason.endswith("Change anything you like."):
        reason = reason.rstrip() + " Change anything you like."
    return {"result": {"tiers": tiers, "reason": reason}}


def _build_tiers():
    g = StateGraph(TierState)
    g.add_node("load", t_load); g.add_node("draft", t_draft); g.add_node("enforce", t_enforce)
    g.set_entry_point("load"); g.add_edge("load", "draft"); g.add_edge("draft", "enforce"); g.add_edge("enforce", END)
    return g.compile()


tiers_graph = _build_tiers()


async def suggest_tiers(data, event_id: str, listing_id: str) -> dict:
    return (await tiers_graph.ainvoke({"data": data, "event_id": event_id, "listing_id": listing_id}))["result"]


# ====================== score ======================
class ScoreState(TypedDict, total=False):
    data: Any
    request_id: str
    req: dict
    e: dict
    facts: str
    draft: ScoreDraft
    result: dict


async def s_load(s: ScoreState) -> ScoreState:
    return {"req": await s["data"].get_request(s["request_id"])}


async def s_check(s: ScoreState) -> ScoreState:
    r = s["req"]
    ev, l = r["event"], r["listing"]
    e = rules.evaluate(ev, l, r)
    total = rules.request_total(r)
    per = total / max(1, rules.num(ev.get("guests")))
    facts = "\n".join([
        f"Expected guests: {rules.intfmt(ev.get('guests'))}" + (f", {rules.intfmt(ev['guestsLast'])} last time" if ev.get("guestsLast") else ""),
        f"Audience: {ev.get('audience') or 'not given'}" + (f", mostly {ev['age']}" if ev.get("age") else ""),
        f"Organizer: {r['organizer'].get('name')}, {r['organizer'].get('delivered') or 0} sponsorships delivered on RokSponsor",
        f"Asks: {rules.money(total)} for {rules.intfmt(ev.get('guests'))} guests ({rules.money(per)} a guest)",
        "Offers in return: " + (" · ".join(x.get("label", "") for x in r.get("returns") or [] if x.get("on") is not False) or "nothing"),
        "Items asked: " + " · ".join(f"{x.get('qty') or ''} {x.get('label')} ({rules.money(x.get('value'))}){' — ' + x['note'] if x.get('note') else ''}".strip() for x in r.get("items") or []),
        "Checks by code: " + "; ".join(f"{x['req'].get('label')}: {'ok' if x['ok'] else 'missed' if x['ok'] is False else 'to check'} ({x['evidence']})" for x in e["rows"]),
    ])
    return {"e": e, "facts": facts}


async def s_rate(s: ScoreState) -> ScoreState:
    r = s["req"]
    l = r["listing"]
    crit = [{"name": c.get("name"), "description": c.get("description"), "weight": c.get("weight")} for c in l.get("criteria") or []]
    task = ("Score this sponsorship request for the sponsor. For each criterion give a rating 0–4 and copy the exact words (from the event, "
            "the request note, the answers or the facts) that justify it. Then a 1–2 sentence summary, up to 2 things that are unclear, and a short "
            f"friendly first Telegram message from {l['org'].get('name')} to {(r['organizer'].get('contact') or {}).get('name') or 'the organizer'} "
            "that asks the most important open question. Don't promise anything in the message.\n"
            f"Criteria: {_j(crit)}")
    ctx = (event_block(r["event"]) + f"\n<request>\n{_j({'note': r.get('note'), 'answers': r.get('answers'), 'tiers': r.get('tiers')})}\n</request>\n"
           + f"<facts>\n{s['facts']}\n</facts>")
    return {"draft": await llm.ask(ScoreDraft, task, ctx)}


async def s_combine(s: ScoreState) -> ScoreState:
    r, e, d = s["req"], s["e"], s["draft"]
    ev, l = r["event"], r["listing"]
    material = "\n".join([ev.get("description") or "", _j(ev.get("needs")), _j(ev.get("offers")), r.get("note") or "", _j(r.get("answers")),
                          _j(r.get("items")), _j(r.get("returns")), s["facts"], ev.get("audience") or "", ev.get("age") or ""])
    ratings = {}
    for x in d.ratings:
        q = x.evidenceQuote.strip().strip("“”\"")
        if q and rules.quote_found(q, material):
            ratings[x.name] = {"rating": x.rating, "evidenceQuote": f"“{q}”" if len(q.split()) > 3 and not q[0].isdigit() else q}
        else:  # no real evidence: at most "Weak"
            ratings[x.name] = {"rating": min(x.rating, 1), "evidenceQuote": "No evidence in the request"}
    hard_miss = any(not m["warn"] for m in e["misses"])
    sc = rules.score_from_ratings(l.get("criteria") or [], ratings, hard_miss)
    material_all = [material, ev.get("name"), l["org"].get("name"), (r["organizer"].get("contact") or {}).get("name")]
    first = d.firstMessage.strip()[:600]
    if first and rules.invents_numbers(first, material_all):
        first = ""
    summary = d.summary.strip()[:400]
    if summary and rules.invents_numbers(summary, material_all):
        summary = ""
    return {"result": {"total": sc["total"], "band": sc["band"], "criteria": sc["criteria"],
                       "checks": [{"requirement": x["req"].get("label"), "ok": x["ok"], "warn": x["warn"], "evidence": x["evidence"]} for x in e["rows"]],
                       "recommendation": rules.recommendation(e, r, l, sc["band"]), "summary": summary,
                       "questions": [q.strip() for q in d.questions if q.strip()][:2], "firstMessage": first}}


def _build_score():
    g = StateGraph(ScoreState)
    for n, f in (("load", s_load), ("check", s_check), ("rate", s_rate), ("combine", s_combine)):
        g.add_node(n, f)
    g.set_entry_point("load"); g.add_edge("load", "check"); g.add_edge("check", "rate"); g.add_edge("rate", "combine"); g.add_edge("combine", END)
    return g.compile()


score_graph = _build_score()


async def score_request(data, request_id: str) -> dict:
    return (await score_graph.ainvoke({"data": data, "request_id": request_id}))["result"]


# ====================== text drafts ======================
class TextState(TypedDict, total=False):
    load: Callable
    task: str
    context: str
    sources: list
    fallback: str
    max_len: int
    text: str


async def x_load(s: TextState) -> TextState:
    task, context, sources, fallback = await s["load"]()
    return {"task": task, "context": context, "sources": sources, "fallback": fallback}


async def x_write(s: TextState) -> TextState:
    try:
        out = await llm.ask(TextDraft, s["task"], s["context"])
        return {"text": out.text.strip()}
    except Exception:
        return {"text": ""}


async def x_guard(s: TextState) -> TextState:
    t = s.get("text") or ""
    if not t or len(t) > s.get("max_len", 700) or rules.invents_numbers(t, s["sources"]):
        t = s["fallback"]
    return {"text": t}


def _build_text():
    g = StateGraph(TextState)
    g.add_node("load", x_load); g.add_node("write", x_write); g.add_node("guard", x_guard)
    g.set_entry_point("load"); g.add_edge("load", "write"); g.add_edge("write", "guard"); g.add_edge("guard", END)
    return g.compile()


text_graph = _build_text()


async def draft_text(loader, max_len: int = 700) -> dict:
    out = await text_graph.ainvoke({"load": loader, "max_len": max_len})
    return {"text": out["text"]}


def note_loader(data, event_id, listing_id, items, returns):
    async def load():
        ev, l = await data.get_event(event_id), await data.get_listing(listing_id)
        sp = l["org"].get("short") or l["org"].get("name")
        gets = [x.get("label", "") for x in returns if x.get("on") is not False]
        need = rules.quote_for(ev, "|".join(g["match"] for g in rules.matched_gives(ev, l)) or "need")
        fallback = (need[:1].upper() + need[1:].rstrip(". ") + ". " if need else "") + f"We'd love {sp} to be our partner" + (f": {rules.join_and([rules.lc_first(g) for g in gets])}." if gets else ".")
        task = (f"Write a 2–3 sentence note from the organizer of {ev['name']} to {l['org'].get('name')}. Say why the event needs what they ask for "
                "(use the event's own words) and what the sponsor gets back. Warm and direct, no greeting line, no sign-off.")
        ctx = event_block(ev) + f"\n<request>\n{_j({'asking_for': items, 'offering_in_return': gets})}\n</request>"
        return task, ctx, [ev.get("description"), _j(ev.get("needs")), _j(items), _j(returns), ev.get("guests"), ev.get("name")], fallback
    return load


def report_loader(data, request_id, guests, numbers, photos):
    async def load():
        r = await data.get_request(request_id)
        ev, sp = r["event"], r["sponsor"]
        exp, g = rules.num(ev.get("guests")), rules.num(guests)
        diff = g - exp if g and exp else 0
        nums = [f"{rules.intfmt(n.get('value'))} {rules.lc_first(n.get('label', ''))}" for n in numbers if n.get("value")]
        done = [rules.lc_first(p.get("label", "")) for p in photos if p.get("done")]
        fallback = " ".join(x for x in [
            f"{rules.intfmt(g)} people came" + (f", {rules.intfmt(diff)} more than planned" if diff > 0 else f", {rules.intfmt(-diff)} fewer than planned" if diff < 0 else "") + "." if g else "",
            (", ".join(nums)[:1].upper() + ", ".join(nums)[1:] + ".") if nums else "",
            f"{sp.get('short') or sp.get('name')} got {rules.join_and(done)}, with photos attached." if done else "",
            f"Thank you for backing {ev['name']}."] if x)
        task = (f"Write a short report (3–4 sentences) from the organizer of {ev['name']} to {sp.get('name')} after the event: how many came, "
                "the numbers, what the sponsor got (with photos attached), and thanks. Use only these facts.")
        ctx = f"<facts>\n{_j({'guests_came': guests, 'guests_expected': ev.get('guests'), 'numbers': numbers, 'sponsor_got': [p.get('label') for p in photos if p.get('done')], 'agreed': r.get('items')})}\n</facts>"
        return task, ctx, [guests, ev.get("guests"), _j(numbers), _j(r.get("items")), str(diff if diff > 0 else -diff), ev.get("name")], fallback
    return load


def decline_loader(data, request_id):
    async def load():
        r = await data.get_request(request_id)
        ev, l = r["event"], r["listing"]
        e = rules.evaluate(ev, l, r)
        sp = l["org"].get("short") or l["org"].get("name")
        misses = [rules.lc_first(m["req"]["label"]) for m in e["misses"]]
        why = (f"it doesn't meet our {'requirement' if len(misses) == 1 else 'requirements'} for {rules.join_and(misses)}" if misses
               else "the package is above what we can give per event right now" if any(x["warn"] for x in e["rows"])
               else f"it isn't the kind of event {sp} is backing this quarter")
        first = ((r["organizer"].get("contact") or {}).get("name") or "there").split(" ")[0]
        fallback = f"Hi {first}, thank you for thinking of {sp} for {ev['name']}. We read it carefully, but {why}. We'd be glad to see a request from you for a future event."
        task = (f"Write a short, kind message (3 sentences) from {l['org'].get('name')} to {first} declining the request for {ev['name']}. "
                "Give the real reason from the checks in plain words, and invite a future request. No promises.")
        ctx = event_block(ev) + f"\n<checks>\n{_j([{'requirement': x['req'].get('label'), 'ok': x['ok'], 'evidence': x['evidence']} for x in e['rows']])}\n</checks>"
        return task, ctx, [ctx, ev.get("name")], fallback
    return load


def rewrite_loader(text):
    async def load():
        task = "Rewrite this event description for sponsors in 2–3 plain sentences. Keep every fact and number; add nothing."
        return task, f"<document>\n{text}\n</document>", [text], text.strip()
    return load
