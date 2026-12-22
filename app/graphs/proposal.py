"""LangGraph: read a proposal (or a few typed lines) and fill the event form, with evidence.

    load ──► read (AI, typed) ──► verify (code) ──► END
      └──► END when the file can't be read

`verify` is where business rules overrule the model: every value must carry a quote that really appears on the
cited page (the page is corrected if the model got it wrong, and the value is dropped if the quote is nowhere),
choices are mapped to the app's allowed lists, dates must be real ISO dates, and a document that isn't an event
proposal is rejected with a plain reason.
"""
from __future__ import annotations

from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from .. import documents, llm, rules
from ..schemas import EventExtraction

LABELS = {"name": "Event name", "type": "Event type", "city": "City", "venue": "Venue", "dates": "Dates", "description": "Description",
          "guests": "Expected guests", "guestsLast": "Guests last time", "audience": "Main audience", "age": "Age group",
          "needs": "What you need from sponsors"}
ORDER = ["name", "type", "city", "venue", "dates", "description", "guests", "guestsLast", "audience", "age", "needs"]
PROPOSAL_WORDS = ["sponsor", "event", "guests", "attendees", "participants", "audience", "venue", "students", "runners", "festival",
                  "hackathon", "proposal", "partner", "benefits", "tickets"]


class State(TypedDict, total=False):
    data: Any                  # Data (Supabase reads) — only for file input
    file_path: str
    text: str
    source: str                # "proposal" | "description"
    pages: list[dict]
    extraction: EventExtraction
    result: dict


async def load(s: State) -> State:
    if s["source"] == "description":
        t = str(s.get("text") or "").strip()
        if len(t) <= 15:
            return {"result": {"status": "rejected", "reason": "Write a few more words about the event.", "fields": [], "missing": [], "offers": []}}
        return {"pages": [{"n": 1, "text": t[:12000]}]}
    kind = documents.kind_of(s["file_path"])
    raw = await s["data"].download(s["file_path"])
    pages = documents.extract_pages(raw, kind)
    if not documents.has_text(pages, kind) and kind == "pdf":
        texts = await llm.ocr_pdf(raw)
        pages = [{"n": i + 1, "text": t} for i, t in enumerate(texts)]
    if not documents.has_text(pages, kind):
        return {"result": {"status": "rejected", "pages": len(pages) or None, "fields": [], "missing": [], "offers": [],
                           "reason": "We couldn't find any text in this file. It may be scanned images we couldn't read. Try the original PDF or Word file, or fill it in yourself."}}
    return {"pages": pages}


async def read(s: State) -> State:
    task = (
        "Fill in an event form for sponsors from the material below. For every answer give the page and a short exact quote. "
        "Leave a value empty when the material doesn't say it: don't guess.\n"
        f"Event type must be one of: {', '.join(rules.EVENT_TYPES)}.\n"
        f"City must be one of: {', '.join(rules.CITIES)}.\n"
        f"Main audience must be one of: {', '.join(rules.AUDIENCES)}.\n"
        f"Age group must be one of: {', '.join(rules.AGES)} (only if ages are stated).\n"
        f"Dates as YYYY-MM-DD. Today is {date.today().isoformat()}; if a year is missing, use the next time that date comes."
    )
    if s["source"] == "description":
        task += "\nThe material is the organizer's own words, not a file: set is_event_proposal true if it describes an event."
    return {"extraction": await llm.ask(EventExtraction, task, documents.as_document(s["pages"]))}


def _field(key: str, value: Any, page: int | None, quote: str, ok: bool) -> dict:
    found = ok and value not in (None, "", [], {})
    return {"key": key, "label": LABELS[key], "value": value if found else "", "sourcePage": page if found else None,
            "quote": quote if found else "", "status": "found" if found else "missing"}


async def verify(s: State) -> State:
    x: EventExtraction = s["extraction"]
    pages = s["pages"]
    all_text = "\n".join(p["text"] for p in pages)
    from_file = s["source"] == "proposal"
    hits = sum(1 for w in PROPOSAL_WORDS if w in all_text.lower())
    if not x.is_event_proposal and hits < 4:
        what = (x.document_kind or "").strip().rstrip(".")
        if from_file:
            reason = (f"This looks like {what if what.lower().startswith(('a ', 'an ')) else 'a ' + what}, not a sponsorship proposal: " if what else "This doesn't look like a sponsorship proposal: ") \
                + "we couldn't find an event name, dates, venue or audience in it."
        else:
            reason = "We couldn't find an event in that. Say what it is, where, when and who comes."
        return {"result": {"status": "rejected", "reason": reason, "pages": len(pages), "fields": [], "missing": [], "offers": []}}

    def cited(key: str, c, value=None, must_quote=True) -> dict:
        v = (c.value if value is None else value)
        if v in (None, ""):
            return _field(key, "", None, "", False)
        page = rules.locate_quote(c.quote, pages, c.page) if c.quote else None
        if page is None:  # the quote isn't there; is the value itself in the text?
            page = rules.locate_quote(str(v), pages, c.page) if isinstance(v, (str, int)) and str(v) else None
            ok = page is not None or not must_quote
            return _field(key, v, page if from_file else None, c.quote if page else "", ok)
        return _field(key, v, page if from_file else None, c.quote, True)

    f = {}
    f["name"] = cited("name", x.name, x.name.value.strip()[:90])
    f["type"] = cited("type", x.type, rules.pick(x.type.value, rules.EVENT_TYPES), must_quote=False)
    f["city"] = cited("city", x.city, rules.pick(x.city.value, rules.CITIES))
    f["venue"] = cited("venue", x.venue, x.venue.value.strip()[:90])
    start, end = rules.iso_date(x.start_date.value), rules.iso_date(x.end_date.value)
    if start and (not end or end < start):
        end = start
    date_quote = x.start_date.quote or x.end_date.quote
    page = rules.locate_quote(date_quote, pages, x.start_date.page) if date_quote else None
    f["dates"] = _field("dates", {"start": start, "end": end} if start else "", page if from_file else None, date_quote if page else "", bool(start and (page or not from_file)))
    desc = x.description.value.strip()[:500]
    desc_ok = bool(desc) and not rules.invents_numbers(desc, [all_text])
    dpage = rules.locate_quote(x.description.quote, pages, x.description.page) if x.description.quote else None
    f["description"] = _field("description", desc, dpage if from_file else None, x.description.quote if dpage else "", desc_ok)
    for key, c in (("guests", x.guests), ("guestsLast", x.guests_last)):
        n = int(c.value) if c.value and c.value > 0 else None
        p = None
        if n:
            p = rules.locate_quote(c.quote, pages, c.page) if c.quote else None
            ok = (p is not None and str(n) in rules.numbers_in(c.quote)) or str(n) in rules.numbers_in(all_text)
            if p is None and ok:
                p = next((pg["n"] for pg in pages if str(n) in rules.numbers_in(pg["text"])), None)
        else:
            ok = False
        f[key] = _field(key, n or "", p if from_file else None, c.quote if ok else "", ok)
    f["audience"] = cited("audience", x.audience, rules.pick(x.audience.value, rules.AUDIENCES), must_quote=False)
    age = rules.pick(x.age.value, rules.AGES)
    f["age"] = cited("age", x.age, age) if age and x.age.quote and rules.locate_quote(x.age.quote, pages) else _field("age", "", None, "", False)
    needs, seen = [], set()
    for n in x.needs[:8]:
        label = n.label.strip().rstrip(".")[:90]
        if not label or label.lower() in seen:
            continue
        p = rules.locate_quote(n.quote, pages, n.page) if n.quote else None
        if from_file and p is None and not rules.quote_found(label, all_text):
            continue  # a need the proposal never states
        seen.add(label.lower())
        needs.append({"label": label, "on": True, "source": {"page": p} if (p and from_file) else None})
    f["needs"] = _field("needs", needs[:6], needs[0]["source"]["page"] if needs and needs[0]["source"] else None, "", bool(needs))
    if not from_file:
        if f["description"]["status"] == "missing" and len(s["text"].strip()) > 20:
            f["description"].update(value=s["text"].strip()[:400], status="found")
        if f["name"]["status"] == "missing" and f["type"]["value"]:
            f["name"].update(value=f"{f['type']['value']} {date.today().year + 1}", status="found")
    offers = list(dict.fromkeys(o.strip().rstrip(".")[:80] for o in x.offers if o.strip()))[:8]
    fields = [f[k] for k in ORDER]
    return {"result": {"status": "valid", "reason": "", "pages": len(pages) if from_file else None, "fields": fields,
                       "missing": [x["key"] for x in fields if x["status"] == "missing"], "offers": offers, "from": s["source"]}}


def _after_load(s: State) -> str:
    return END if s.get("result") else "read"


def build():
    g = StateGraph(State)
    g.add_node("load", load)
    g.add_node("read", read)
    g.add_node("verify", verify)
    g.set_entry_point("load")
    g.add_conditional_edges("load", _after_load, {"read": "read", END: END})
    g.add_edge("read", "verify")
    g.add_edge("verify", END)
    return g.compile()


graph = build()


async def process_proposal(data, file_path: str) -> dict:
    return (await graph.ainvoke({"data": data, "file_path": file_path, "source": "proposal"}))["result"]


async def describe_event(text: str) -> dict:
    return (await graph.ainvoke({"text": text, "source": "description"}))["result"]
