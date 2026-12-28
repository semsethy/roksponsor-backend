"""LangGraph: read a proposal (or a few typed lines) and fill the event form, with evidence.

    load ──► read (AI, typed) ──► verify (code) ──► END
      └──► END when the file can't be read

`verify` is where business rules overrule the model: every value must carry a quote that really appears on the
cited page (the page is corrected if the model got it wrong, and the value is dropped if the quote is nowhere),
choices are mapped to the app's allowed lists, dates must be real ISO dates, and a document that isn't an event
proposal is rejected with a plain reason.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from .. import documents, llm, rules
from ..schemas import EventExtraction, PackageTable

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
    raw: bytes                 # the file itself, for reading package tables from their layout
    mime: str
    table: PackageTable | None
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
    mime = documents.mime_of(s["file_path"])
    if not documents.has_text(pages, kind) and kind in ("pdf", "image"):
        texts = await llm.ocr_file(raw, mime)
        pages = [{"n": i + 1, "text": t} for i, t in enumerate(texts)]
    if not documents.has_text(pages, "pdf" if kind == "image" else kind):
        return {"result": {"status": "rejected", "pages": len(pages) or None, "fields": [], "missing": [], "offers": [],
                           "reason": "We couldn't find any text in this file. It may be scanned images we couldn't read. Try the original PDF or Word file, or fill it in yourself."}}
    return {"pages": pages, **({"raw": raw, "mime": mime} if kind in ("pdf", "image") else {})}


PACKAGE_WORDS = re.compile(r"\b(package|tier|level|sponsor(ship)?|platinum|diamond|gold|silver|bronze|title|partner|in[- ]kind|entitlement)s?\b", re.I)
TABLE_TASK = (
    "This file is from an event looking for sponsors. Read its sponsorship packages (also called tiers, levels, categories or "
    "entitlements) exactly as the organizer wrote them, the way they are laid out on the page.\n"
    "- Packages are often columns of a comparison table, with benefits as rows. A tick, check mark or YES means the package "
    "has that benefit; NO, a cross, a dash or an empty cell means it doesn't, so leave it out of that package.\n"
    "- When a cell gives a size, amount or level (Large, Small, 5 seconds, 2 days, 4 passes), keep the benefit and put that in detail.\n"
    "- Keep the headings that rows sit under (Phase II: Battle Zone, Post event) in group.\n"
    "- Prices: the number and its currency code as printed ($ is USD unless the document says another dollar). "
    "No price for in-kind or 'on request' packages.\n"
    "- Places: '3 places', 'limit 1', '2 companies max' are places; 'unlimited' is no limit.\n"
    "- Add-ons and activations sold on top of a package are packages with addon true.\n"
    "- A note for all packages, such as prices excluding VAT, goes in note.\n"
    "Copy names and words closely and never invent a package, price or benefit."
)


async def table(s: State) -> State:
    """Package tables lose their columns when a PDF becomes text, so the model also reads them from the file itself.
    What it finds still goes through the same checks as everything else (see _packages)."""
    if not s.get("raw") or not PACKAGE_WORDS.search("\n".join(p["text"] for p in s["pages"])):
        return {"table": None}
    try:
        return {"table": await llm.ask_file(PackageTable, TABLE_TASK, s["raw"], s["mime"])}
    except Exception:  # the text answer still has packages
        return {"table": None}


async def read(s: State) -> State:
    task = (
        "Fill in an event form for sponsors from the material below. For every answer give the page and a short exact quote. "
        "Leave a value empty when the material doesn't say it: don't guess.\n"
        f"Event type must be one of: {', '.join(rules.EVENT_TYPES)}.\n"
        f"City must be one of: {', '.join(rules.CITIES)}.\n"
        f"Main audience must be one of: {', '.join(rules.AUDIENCES)}.\n"
        f"Age group must be one of: {', '.join(rules.AGES)} (only if ages are stated).\n"
        f"Dates as YYYY-MM-DD. Today is {date.today().isoformat()}; if a year is missing, use the next time that date comes.\n"
        "Most important: find the sponsorship packages (also called tiers, levels, categories or entitlements), with each one's price, "
        "currency, number of places, and everything the sponsor gets in it. They are often a table with packages as columns: a tick or "
        "YES means included, NO or a blank means not; a size or amount (Large, 5 seconds) goes in the benefit's detail, and the heading "
        "a row sits under goes in its group. Copy names and prices exactly; leave a price empty if none is stated (in-kind)."
    )
    if s["source"] == "description":
        task += "\nThe material is the organizer's own words, not a file: set is_event_proposal true if it describes an event."
    return {"extraction": await llm.ask(EventExtraction, task, documents.as_document(s["pages"]))}


def _packages(found: list, pages: list[dict], all_text: str, page_of) -> list[dict]:
    """Only packages the document really names; a price only if that number is in the document; no benefit with a
    number the document doesn't have."""
    out, seen = [], set()
    for p in found:
        name = p.name.strip().rstrip(":.")[:60]
        page = rules.locate_quote(p.quote, pages, p.page) if p.quote else None
        if page is None or not rules.quote_found(name, pages[page - 1]["text"]):
            page = rules.locate_quote(name, pages, p.page)
        if not name or page is None or name.lower() in seen:
            continue
        seen.add(name.lower())
        price = p.price if p.price and not (rules.numbers_in(f"{p.price:.2f}") - rules.numbers_in(all_text)) else None
        benefits = [{"label": b.label, "detail": b.detail, "group": b.group} for b in p.benefits
                    if b.label.strip() and not rules.invents_numbers(f"{b.label} {b.detail} {b.group}", [all_text])]
        places = p.places if p.places and str(p.places) in rules.numbers_in(all_text) else None
        n = page_of(page)
        out.append({"id": f"p{len(out) + 1}", "name": name, "price": price, "currency": p.currency if price else "", "places": places,
                    "kind": "in_kind" if p.in_kind else "cash", "addon": bool(p.addon), "note": p.note if p.note and not rules.invents_numbers(p.note, [all_text]) else "",
                    "benefits": benefits, "ai": True, "source": {"page": n} if n else None})
    usd = rules.currency_code(next((x["currency"] for x in out if x["currency"]), ""), "USD")
    return rules.clean_packages(out, usd)


def _note(note: str, all_text: str) -> str:
    note = (note or "").strip()[:200]
    return note if note and not rules.invents_numbers(note, [all_text]) else ""


def _ideas(x: EventExtraction, pages: list[dict], page_of, have: list[str]) -> list[dict]:
    """Other useful facts to offer as "add something else": each must be backed by words in the file, and be new."""
    out, seen = [], {h.strip().lower() for h in have if h}
    for i in x.ideas:
        title, value = i.title.strip().rstrip(":.")[:60], i.value.strip()[:160]
        page = rules.locate_quote(i.quote, pages, i.page) if i.quote else None
        if i.section not in ("event", "who", "need", "give") or not title or title.lower() in seen or page is None:
            continue
        if rules.invents_numbers(f"{title} {value}", [i.quote, pages[page - 1]["text"]]):
            continue
        seen.add(title.lower())
        out.append({"id": f"idea{len(out) + 1}", "section": i.section, "title": title, "value": value, "page": page_of(page), "quote": i.quote.strip()[:200]})
    return out[:8]


def _field(key: str, value: Any, page: int | None, quote: str, ok: bool) -> dict:
    found = ok and value not in (None, "", [], {})
    return {"key": key, "label": LABELS[key], "value": value if found else "", "sourcePage": page if found else None,
            "quote": quote if found else "", "status": "found" if found else "missing"}


async def verify(s: State) -> State:
    x: EventExtraction = s["extraction"]
    pages = s["pages"]
    all_text = "\n".join(p["text"] for p in pages)
    from_file = s["source"] == "proposal"
    # Word and text files have no pages of their own (documents.py cuts them into parts), so no page number is shown
    paged = from_file and documents.kind_of(s["file_path"]) in ("pdf", "pptx")
    page_of = lambda n: n if paged else None  # noqa: E731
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
    t = s.get("table")
    packages = _packages(t.packages, pages, all_text, page_of) if t and t.packages else []
    if not packages:
        packages = _packages(x.packages, pages, all_text, page_of)
    note = _note((t.note if t and t.packages else "") or x.package_note, all_text)
    ideas = _ideas(x, pages, page_of, [n["label"] for n in needs] + offers + [p["name"] for p in packages])
    if from_file and not paged:
        for v in f.values():
            v["sourcePage"] = None
        for n in needs:
            n["source"] = None
    fields = [f[k] for k in ORDER]
    return {"result": {"status": "valid", "reason": "", "pages": len(pages) if paged else None, "fields": fields, "packages": packages, "packageNote": note, "ideas": ideas,
                       "missing": [x["key"] for x in fields if x["status"] == "missing"], "offers": offers, "from": s["source"]}}


def _after_load(s: State) -> str:
    return END if s.get("result") else "read"


def build():
    g = StateGraph(State)
    g.add_node("load", load)
    g.add_node("table", table)
    g.add_node("read", read)
    g.add_node("verify", verify)
    g.set_entry_point("load")
    g.add_conditional_edges("load", _after_load, {"read": "table", END: END})
    g.add_edge("table", "read")
    g.add_edge("read", "verify")
    g.add_edge("verify", END)
    return g.compile()


graph = build()


async def process_proposal(data, file_path: str) -> dict:
    return (await graph.ainvoke({"data": data, "file_path": file_path, "source": "proposal"}))["result"]


async def describe_event(text: str) -> dict:
    return (await graph.ainvoke({"text": text, "source": "description"}))["result"]


async def read_packages(data, file_path: str) -> dict:
    """Packages only, from any file or screenshot (the "Read them from a file" button in the packages part).
    Unlike a whole proposal, a page with nothing but a package table is fine here."""
    s: State = {"data": data, "file_path": file_path, "source": "proposal"}
    s.update(await load(s))
    if s.get("result"):
        return {"status": "rejected", "reason": s["result"]["reason"], "packages": [], "packageNote": ""}
    s.update(await table(s))
    pages = s["pages"]
    all_text = "\n".join(p["text"] for p in pages)
    t = s.get("table")
    if not (t and t.packages):
        t = await llm.ask(PackageTable, TABLE_TASK, documents.as_document(pages))
    paged = documents.kind_of(file_path) in ("pdf", "pptx")
    packages = _packages(t.packages, pages, all_text, lambda n: n if paged else None)
    if not packages:
        return {"status": "rejected", "reason": "We couldn't find sponsor packages in this file. Add them yourself, or try the page with the package table.", "packages": [], "packageNote": ""}
    return {"status": "valid", "packages": packages, "packageNote": _note(t.note, all_text)}
