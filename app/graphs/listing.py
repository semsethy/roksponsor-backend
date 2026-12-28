"""LangGraph: the sponsor's listing.

draft from policy:      load ──► read (AI, typed) ──► verify (code) ──► END   (a policy file, or the sponsor's own words)
interpret requirement:  code first ("500+ guests" never needs AI) ──► AI only for the rest ──► verify (code)
suggest criteria:       AI ──► code makes the weights whole numbers that total exactly 100
"""
from __future__ import annotations

import re
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from .. import documents, llm, rules
from ..schemas import CriteriaDraft, Criterion, PolicyDraft, RequirementReading


class State(TypedDict, total=False):
    data: Any
    file_path: str
    text: str
    pages: list[dict]
    draft: PolicyDraft
    result: dict


async def load(s: State) -> State:
    if not s.get("file_path"):                      # described in the sponsor's own words
        t = str(s.get("text") or "").strip()
        if len(t) <= 15:
            return {"result": {"status": "rejected", "reason": "Write a few more words about what you give.", "pages": None}}
        return {"pages": [{"n": 1, "text": t[:12000]}]}
    kind = documents.kind_of(s["file_path"])
    raw = await s["data"].download(s["file_path"])
    pages = documents.extract_pages(raw, kind)
    if not documents.has_text(pages, kind) and kind == "pdf":
        pages = [{"n": i + 1, "text": t} for i, t in enumerate(await llm.ocr_pdf(raw))]
    if not documents.has_text(pages, kind):
        return {"result": {"status": "rejected", "reason": "We couldn't find any text in this file. Try the original PDF or Word file, or type it in.", "pages": len(pages) or None}}
    return {"pages": pages}


async def read(s: State) -> State:
    task = ("Draft a sponsor's listing from their sponsorship policy. List what they give events (category, value in US dollars, limits), "
            "what they want back (star what they want most), the requirements an event must meet, and any named packages. "
            f"Requirement rules the app checks itself: city (cities from {', '.join(rules.CITIES)}), minGuests (number), notice (days), "
            "need (words the event must mention, separated by |), maxTotal (US dollars per event), wantsMost (how many starred wants). "
            "Anything else becomes a question to the organizer: yes_no, number, choice or text. Cite the page and an exact quote for each item.")
    return {"draft": await llm.ask(PolicyDraft, task, documents.as_document(s["pages"]))}


def _page(pages, p, q, label):
    return rules.locate_quote(q, pages, p) if q else (rules.locate_quote(label, pages, p) if label else None)


async def verify(s: State) -> State:
    d, pages = s["draft"], s["pages"]
    all_text = "\n".join(p["text"] for p in pages)
    if not d.is_sponsorship_policy and not re.search(r"sponsor|partner|support|events?", all_text, re.I):
        what = (d.document_kind or "").strip()
        if not s.get("file_path"):
            return {"result": {"status": "rejected", "pages": None, "reason": "We couldn't find what you give or what you want back in that. Add a sentence about each."}}
        return {"result": {"status": "rejected", "pages": len(pages),
                           "reason": f"This looks like {what or 'something else'}, not a sponsorship policy: we couldn't find what you give or what you want back."}}
    gives = []
    for g in d.gives[:10]:
        cat = rules.pick(g.category, rules.CATEGORIES) or ("promo" if re.search(r"code|voucher|discount", g.label, re.I) else "cash" if re.search(r"^cash|money", g.label, re.I) else "products")
        unit = g.unitValue if g.unitValue and g.unitValue > 0 else None
        qty = g.maxQty if g.maxQty and g.maxQty > 0 else None
        mx = g.max if g.max and g.max > 0 else (round(unit * qty) if unit and qty else None)
        nums_ok = not rules.invents_numbers(" ".join(str(x) for x in (unit or "", qty or "", g.max or "")), [all_text, str(round(unit * qty)) if unit and qty else ""])
        if not nums_ok:
            unit, qty, mx = None, None, None  # numbers the policy doesn't state: the sponsor fills them in
        gives.append({"category": cat, "label": g.label.strip()[:80], "detail": g.detail.strip()[:120], "unitValue": unit, "maxQty": qty, "max": mx or 0,
                      "sourcePage": _page(pages, g.page, g.quote, g.label)})
    wants = [{"label": w.label.strip()[:80], "starred": bool(w.starred), "sourcePage": _page(pages, w.page, w.quote, w.label)} for w in d.wantsBack[:10] if w.label.strip()]
    reqs = []
    for r in d.requirements[:10]:
        label = r.label.strip()[:100]
        if not label:
            continue
        rule = None
        if r.rule:
            v = r.rule.value
            rule = rules.clean_rule({"kind": r.rule.kind, "value": v.split(",") if r.rule.kind == "city" else v})
        rule = rule or rules.rule_from_text(label)
        src = _page(pages, r.page, r.quote, label)
        if rule:
            reqs.append({"label": label, "type": "rule", "rule": rule, "sourcePage": src})
        else:
            t = r.type if r.type in ("yes_no", "number", "choice", "text") else "yes_no"
            item = {"label": label, "type": t, "sourcePage": src}
            if t == "choice" and r.options:
                item["options"] = [o.strip() for o in r.options if o.strip()][:6]
            reqs.append(item)
    tiers = [{"name": t.name.strip()[:40], "total": round(t.total), "summary": t.summary.strip()[:120]} for t in d.tiers[:3]
             if t.name.strip() and t.total > 0 and not rules.invents_numbers(str(round(t.total)), [all_text])]
    if not s.get("file_path"):                      # words have no pages to point at
        for x in (*gives, *wants, *reqs):
            x["sourcePage"] = None
    return {"result": {"status": "valid", "pages": len(pages) if s.get("file_path") else None, "title": d.title.strip()[:70], "gives": gives, "wantsBack": wants, "requirements": reqs, "tiers": tiers}}


def _after_load(s: State) -> str:
    return END if s.get("result") else "read"


def build():
    g = StateGraph(State)
    g.add_node("load", load); g.add_node("read", read); g.add_node("verify", verify)
    g.set_entry_point("load")
    g.add_conditional_edges("load", _after_load, {"read": "read", END: END})
    g.add_edge("read", "verify"); g.add_edge("verify", END)
    return g.compile()


graph = build()


async def draft_from_policy(data, file_path: str = "", text: str = "") -> dict:
    return (await graph.ainvoke({"data": data, "file_path": file_path, "text": text}))["result"]


# ---------- small ones ----------
class ReqState(TypedDict, total=False):
    text: str
    rule: dict
    reading: RequirementReading
    result: dict


async def r_code(s: ReqState) -> ReqState:
    rule = rules.rule_from_text(s["text"])
    if rule:
        label = re.sub(r"\s+", " ", s["text"]).strip().rstrip(".")
        return {"result": {"label": label[:1].upper() + label[1:100], "type": "number" if rule["kind"] in ("minGuests", "notice", "maxTotal") else "text", "rule": rule}}
    return {}


async def r_ai(s: ReqState) -> ReqState:
    task = ("Turn this sponsor requirement into a short label and the kind of answer to ask the organizer: yes_no, number, choice (give 2–5 options) or text. "
            "If it's about city, number of guests, days of notice, budget limit or what the event must mention, also give the rule.")
    return {"reading": await llm.ask(RequirementReading, task, f"<document>\n{s['text']}\n</document>")}


async def r_verify(s: ReqState) -> ReqState:
    x = s["reading"]
    rule = rules.clean_rule({"kind": x.rule.kind, "value": x.rule.value.split(",") if x.rule.kind == "city" else x.rule.value}) if x.rule else None
    t = x.type if x.type in ("yes_no", "number", "choice", "text") else "text"
    out = {"label": (x.label.strip() or s["text"].strip())[:100], "type": t}
    if t == "choice":
        out["options"] = [o.strip() for o in x.options if o.strip()][:5] or ["Yes", "No"]
    if rule:
        out["rule"] = rule
    return {"result": out}


def _req_graph():
    g = StateGraph(ReqState)
    g.add_node("code", r_code); g.add_node("ai", r_ai); g.add_node("verify", r_verify)
    g.set_entry_point("code")
    g.add_conditional_edges("code", lambda s: END if s.get("result") else "ai", {"ai": "ai", END: END})
    g.add_edge("ai", "verify"); g.add_edge("verify", END)
    return g.compile()


req_graph = _req_graph()


async def interpret_requirement(text: str) -> dict:
    if not text.strip():
        return {"label": "", "type": "text"}
    return (await req_graph.ainvoke({"text": text}))["result"]


async def suggest_criteria(objective: str) -> dict:
    task = ("Suggest 3 to 5 criteria a sponsor should use to score event requests, given their objective. Each has a short name, a one-line "
            "plain description, and a weight (they will be scaled to total 100). Always include one about how much the event needs what the sponsor gives.")
    d = await llm.ask(CriteriaDraft, task, f"<document>\nObjective: {objective}\n</document>")
    crit = [c for c in d.criteria if c.name.strip()][:5]
    extra = [Criterion(name="Need for what you give", description="The event needs what you offer, in its own words.", weight=35),
             Criterion(name="Brand visibility", description="Logo, posts and stage mentions you get back.", weight=20),
             Criterion(name="Audience size", description="Number of guests against your minimum.", weight=15)]
    for c in extra:
        if len(crit) >= 3:
            break
        if c.name.lower() not in {x.name.lower() for x in crit}:
            crit.append(c)
    weights = rules.normalise_weights([c.weight for c in crit])
    return {"criteria": [{"name": c.name.strip()[:40], "description": c.description.strip()[:120], "weight": w} for c, w in zip(crit, weights)]}
