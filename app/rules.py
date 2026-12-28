"""Business rules in code. AI never decides these.

A straight port of public/js/lib/fit.js (rule checks, bands), plus the rules the service applies to everything the
model returns: tier limits, score arithmetic, weights that total 100, allowed values, and checks that a quote really
appears in the document. Same input, same answer, every time.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Iterable

# keep in step with public/js/config.js
EVENT_TYPES = ["Hackathon", "Youth programme", "Workshop or bootcamp", "Run or sports", "Concert or music", "Food fair",
               "Startup event", "Community or volunteering", "Book or arts event", "Festival"]
CITIES = ["Phnom Penh", "Siem Reap", "Battambang", "Kampot", "Sihanoukville", "Kampong Chhnang", "Kampong Cham", "Online"]
AUDIENCES = ["Students", "Young professionals", "Families", "Founders", "Runners", "Music fans", "Volunteers", "General public"]
AGES = ["Under 18", "18–24", "20–30", "25–40", "All ages"]
CATEGORIES = ["cash", "products", "promo", "services", "other"]
RULE_KINDS = ["city", "minGuests", "notice", "need", "maxTotal", "wantsMost"]
REQ_TYPES = ["rule", "yes_no", "number", "choice", "text"]
RATING_TEXT = ["No evidence", "Weak", "Some", "Good", "Strong"]
MAX_TIERS = 10           # packages on an event, and in a request
MAX_BENEFITS = 40        # benefits in one package
# What one US dollar buys, roughly. Only used to compare a package with a sponsor's budget (which is in dollars) and to
# show "about $…" next to a price in another currency; the organizer's own price and currency are always what's shown.
# Change them with the FX_RATES setting (for example "SGD=1.35,THB=34").
USD_RATES = {"USD": 1.0, "KHR": 4020.0, "SGD": 1.35, "THB": 34.0, "VND": 26000.0, "MYR": 4.3, "IDR": 16500.0, "PHP": 58.0,
             "LAK": 21800.0, "MMK": 2100.0, "EUR": 0.86, "GBP": 0.75, "JPY": 155.0, "KRW": 1450.0, "CNY": 7.15, "HKD": 7.8,
             "TWD": 31.0, "INR": 88.0, "AUD": 1.52, "NZD": 1.72, "CAD": 1.38}
CURRENCY_SIGNS = {"$": "USD", "US$": "USD", "S$": "SGD", "៛": "KHR", "฿": "THB", "€": "EUR", "£": "GBP", "¥": "JPY", "₩": "KRW", "₫": "VND", "RM": "MYR", "Rp": "IDR", "₱": "PHP", "A$": "AUD"}
SUGGESTED_TIERS = 3      # how many AI may make up when the event has no packages of its own


# ---------- small helpers (util.js) ----------
def num(v: Any) -> float:
    s = re.sub(r"[^\d.\-]", "", "" if v is None else str(v))
    try:
        return float(s) if s not in ("", "-", ".") else 0.0
    except ValueError:
        return 0.0


def money(n: Any) -> str:
    return "$" + f"{round(num(n)):,}"


def rates() -> dict:
    out = dict(USD_RATES)
    try:
        from .config import settings
        for part in str(getattr(settings, "fx_rates", "") or "").split(","):
            k, _, v = part.partition("=")
            if k.strip().upper() and num(v) > 0:
                out[k.strip().upper()] = num(v)
    except Exception:  # a bad setting must never break pricing
        pass
    return out


def currency_code(v: Any, default: str = "USD") -> str:
    """'SGD', 'sgd', 'S$', 'Singapore dollars'... as a 3-letter code; anything else stays as the organizer wrote it
    (3 letters, upper case) so a currency we don't know is still shown, just not compared with a budget."""
    t = str(v or "").strip()
    if not t:
        return default
    if t in CURRENCY_SIGNS:
        return CURRENCY_SIGNS[t]
    words = {"dollar": "USD", "riel": "KHR", "singapore": "SGD", "baht": "THB", "dong": "VND", "ringgit": "MYR", "rupiah": "IDR",
             "peso": "PHP", "kip": "LAK", "kyat": "MMK", "euro": "EUR", "pound": "GBP", "yen": "JPY", "won": "KRW", "yuan": "CNY", "rmb": "CNY"}
    low = t.lower()
    for w, code in sorted(words.items(), key=lambda x: -len(x[0])):
        if w in low and not (w == "dollar" and "singapore" in low):
            return code
    code = re.sub(r"[^A-Za-z]", "", t).upper()[:3]
    return code if len(code) == 3 else default


def to_usd(amount: Any, currency: str | None) -> float | None:
    """The amount in US dollars, or None when we don't know the currency's rate."""
    r = rates().get(currency_code(currency))
    return round(num(amount) / r, 2) if r else None


def money_in(amount: Any, currency: str | None) -> str:
    cur = currency_code(currency)
    if cur == "USD":
        return money(amount)
    n = num(amount)
    return f"{cur} {round(n):,}" if n >= 1 or n == 0 else f"{cur} {n:,.2f}"


def intfmt(n: Any) -> str:
    return f"{round(num(n)):,}"


def lc_first(s: str) -> str:
    if not s or re.match(r"^\S*[a-z][A-Z]", s) or re.match(r"^[A-Z]{2}", s):
        return s
    return s[0].lower() + s[1:]


def join_and(items: Iterable[str]) -> str:
    items = [x for x in items if x]
    return "".join(items) if len(items) <= 1 else ", ".join(items[:-1]) + " and " + items[-1]


def days_until(iso: str | None, today: date | None = None) -> int | None:
    if not iso:
        return None
    try:
        y, m, d = (int(x) for x in str(iso)[:10].split("-"))
        return (date(y, m, d) - (today or date.today())).days
    except Exception:
        return None


def _re(pattern: str) -> re.Pattern | None:
    try:
        return re.compile(pattern, re.I)
    except re.error:
        return None


# ---------- fit.js ----------
def event_text(ev: dict) -> str:
    return ". ".join([ev.get("description") or ""] + [n.get("label", "") for n in ev.get("needs") or [] if n.get("on") is not False])


def quote_for(ev: dict, pattern: str) -> str:
    rx = _re(pattern)
    if not rx:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", str(ev.get("description") or "")) + [n.get("label", "") for n in ev.get("needs") or [] if n.get("on") is not False]
    hit = next((s for s in sentences if s and rx.search(s)), None)
    if not hit:
        return ""
    clause = next((c for c in re.split(r",\s+(?:so|and|but)\s+", hit, flags=re.I) if rx.search(c)), hit)
    return re.sub(r"^(So|And)\s+", "", re.sub(r"[.\s]+$", "", clause), flags=re.I)


def tier_total(t: dict | None) -> float:
    return sum(num(i.get("value")) for i in (t or {}).get("items") or [])


def request_total(req: dict) -> float:
    return sum(num(i.get("value")) for i in req.get("items") or [])


def _alt_tier(req: dict) -> dict | None:
    alts = sorted(({"name": t.get("name"), "total": tier_total(t)} for t in req.get("tiers") or [] if not t.get("main")), key=lambda x: x["total"])
    return alts[0] if alts and alts[0]["total"] else None


def matched_gives(ev: dict, listing: dict) -> list[dict]:
    text = event_text(ev)
    out = []
    for g in listing.get("gives") or []:
        rx = _re(g.get("match") or "")
        if g.get("match") and rx and rx.search(text):
            out.append(g)
    return out


def _check_rule(r: dict, ev: dict, req: dict | None, listing: dict, today: date | None) -> dict | None:
    rule = r.get("rule") or {}
    v = rule.get("value")
    kind = rule.get("kind")
    if kind == "city":
        return {"ok": (ev.get("city") in (v or [])), "evidence": ev.get("city") or "No city given"}
    if kind == "minGuests":
        return {"ok": num(ev.get("guests")) >= num(v), "evidence": f"{intfmt(ev['guests'])} expected" if ev.get("guests") else "Guests not given"}
    if kind == "notice":
        d = days_until(ev.get("start"), today)
        return {"ok": d is not None and d >= num(v), "evidence": "Dates not fixed" if d is None else "Already happened" if d < 0 else f"{d} days away"}
    if kind == "need":
        q = quote_for(ev, str(v or ""))
        return {"ok": bool(q), "evidence": f"“{q}”" if q else "Not mentioned in the event"}
    if kind == "maxTotal":
        if not req:
            return None
        t = request_total(req)
        over = t - num(v)
        alt = _alt_tier(req)
        ev_text = f"Asks {money(t)}" if over <= 0 else f"Asks {money(t)}: {money(over)} over." + (f" Their “{alt['name']}” tier is {money(alt['total'])}." if alt else "")
        return {"ok": over <= 0, "warn": over > 0, "evidence": ev_text}
    if kind == "wantsMost":
        starred = [w for w in listing.get("wants") or [] if w.get("starred")]
        if not starred:
            return None
        if req:
            got = sum(1 for w in starred if any(x.get("wantId") == w.get("id") and x.get("on") is not False for x in req.get("returns") or []))
        else:
            if not ev.get("offers"):
                return None
            got = sum(1 for w in starred if w.get("match") and _re(w["match"]) and any(_re(w["match"]).search(o) for o in ev.get("offers") or []))
        need = min(int(num(v)) or len(starred), len(starred))
        return {"ok": got >= need, "evidence": f"Offers all {len(starred)}" if got == len(starred) else f"Offers {got} of {len(starred)}"}
    return None


def _check_answer(r: dict, req: dict | None) -> dict:
    a = (req or {}).get("answers", {}).get(r.get("id")) if req else None
    if a is None or a == "":
        return {"ok": None, "evidence": "Not answered"}
    t = r.get("type")
    if t == "yes_no":
        return {"ok": a == "yes", "evidence": "Yes" if a == "yes" else "No"}
    if t == "number":
        return {"ok": r.get("min") is None or num(a) >= num(r.get("min")), "evidence": intfmt(a)}
    if t == "choice":
        return {"ok": not r.get("accept") or a in r["accept"], "evidence": str(a)}
    return {"ok": None, "warn": True, "evidence": f"“{str(a)[:120]}”"}


def evaluate(ev: dict, listing: dict, req: dict | None = None, today: date | None = None) -> dict:
    """Checks an event (and optionally a request) against a listing, exactly like fit.js evaluate()."""
    rows = []
    for r in listing.get("requirements") or []:
        res = _check_rule(r, ev, req, listing, today) if r.get("type") == "rule" else (_check_answer(r, req) if req else None)
        if res:
            rows.append({"req": r, "ok": res["ok"], "warn": bool(res.get("warn")), "evidence": res["evidence"]})
    counted = [x for x in rows if x["ok"] is not None]
    meets = sum(1 for x in counted if x["ok"])
    total = len(counted)
    misses = [x for x in rows if x["ok"] is False]
    need_match = len(matched_gives(ev, listing))
    gap = total - meets
    band = "Strong" if gap == 0 and need_match else "Good" if gap <= 1 and (need_match or gap == 0) else "Partial"
    return {"rows": rows, "meets": meets, "total": total, "misses": misses, "band": band, "needMatch": need_match}


def rank_score(e: dict) -> float:
    return ((e["meets"] / e["total"]) * 100 if e["total"] else 50) + e["needMatch"] * 8


# ---------- evidence: a quote must really be in the source ----------
def _norm(s: str) -> str:
    s = str(s or "").lower().replace("’", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'$%-]", " ", s)).strip()


def quote_found(quote: str, text: str) -> bool:
    """True when the quote appears in the text (ignoring case, punctuation and spacing), or nearly all its words do."""
    q, t = _norm(quote), _norm(text)
    if not q:
        return False
    if q in t:
        return True
    words = [w for w in q.split() if len(w) > 2]
    if len(words) < 3:
        return False
    tw = set(t.split())
    return sum(1 for w in words if w in tw) / len(words) >= 0.85


def locate_quote(quote: str, pages: list[dict], hint: int | None = None) -> int | None:
    """The page a quote is on: the model's page if it's right, otherwise wherever it really is, else None."""
    if hint and 1 <= hint <= len(pages) and quote_found(quote, pages[hint - 1]["text"]):
        return hint
    for p in pages:
        if quote_found(quote, p["text"]):
            return p["n"]
    return None


def pick(value: str | None, allowed: list[str]) -> str:
    """Map a model's free text onto one of the allowed values, or "" if none fits."""
    if not value:
        return ""
    v = str(value).strip().lower()
    for a in allowed:
        if a.lower() == v:
            return a
    for a in allowed:
        if a.lower() in v or v in a.lower():
            return a
    return ""


def iso_date(v: str | None) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(v or ""))
    if not m:
        return ""
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return ""


def _canon(x: str) -> str:
    f = float(x.replace(",", ""))
    return str(int(f)) if f.is_integer() else repr(f)


def numbers_in(text: str) -> set[str]:
    """Numbers in a text, written one way: "1,000" and "1000" are the same, so are "1.50" and "1.5"."""
    return {_canon(x) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or ""))}


def invents_numbers(draft: str, allowed_sources: Iterable[str]) -> bool:
    """A draft may only use numbers that appear in what it was given (no made-up facts)."""
    allowed = set()
    for s in allowed_sources:
        allowed |= numbers_in(str(s))
    extra = {n for n in numbers_in(draft) if n not in allowed and not (float(n).is_integer() and float(n) <= 12)}  # small counts ("two", "3 posts") are fine
    return bool(extra)


# ---------- weights and scores ----------
def normalise_weights(weights: list[float]) -> list[int]:
    """Integer weights that total exactly 100, keeping the proportions (largest remainder)."""
    w = [max(0.0, float(x or 0)) for x in weights]
    if not w:
        return []
    s = sum(w) or len(w)
    raw = [(x if sum(w) else 1) * 100 / s for x in w]
    out = [math.floor(x) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)[: 100 - sum(out)]:
        out[i] += 1
    return out


def score_from_ratings(criteria: list[dict], ratings: dict[str, dict], has_hard_miss: bool) -> dict:
    """points = round(weight × rating ÷ 4); total = sum; a request that misses a requirement is never Strong."""
    rows = []
    for c in criteria:
        r = ratings.get(c.get("name"), {})
        rating = max(0, min(4, int(r.get("rating", 0) or 0)))
        mx = int(num(c.get("weight")))
        rows.append({"name": c.get("name"), "rating": rating, "ratingText": RATING_TEXT[rating], "points": round(mx * rating / 4), "max": mx,
                     "evidenceQuote": r.get("evidenceQuote", "")})
    total = sum(r["points"] for r in rows)
    band = "Strong" if total >= 75 else "Good" if total >= 55 else "Partial"
    if has_hard_miss and band == "Strong":
        band = "Good"
    return {"criteria": rows, "total": max(0, min(100, total)), "band": band}


def recommendation(e: dict, req: dict, listing: dict, band: str) -> str:
    misses = [lc_first(m["req"]["label"]) for m in e["misses"] if not m["warn"]]
    max_rule = next((x for x in listing.get("requirements") or [] if (x.get("rule") or {}).get("kind") == "maxTotal"), None)
    total = request_total(req)
    over = total - num(max_rule["rule"]["value"]) if max_rule and total > num(max_rule["rule"]["value"]) else 0
    alt = _alt_tier(req)
    if misses:
        return f"Misses {join_and(misses)}. You can still say yes: a smaller package may suit."
    if over:
        return f"A good match, but {money(over)} over your limit. " + (f"Their “{alt['name']}” tier ({money(alt['total'])}) fits." if alt else "Ask them for a smaller package.")
    return "A strong match for your listing. Worth a message." if band == "Strong" else "A reasonable match. Check the details in your first message."


# ---------- tiers ----------
def enforce_tiers(raw_tiers: list[dict], listing: dict, event: dict) -> list[dict]:
    """Make the model's tiers safe: only things the sponsor gives, within each give's limits, 1–3 tiers, one main,
    and at least one tier within the sponsor's maxTotal (the main tier may go over only if a cheaper one fits)."""
    gives = {g["id"]: g for g in listing.get("gives") or [] if g.get("id")}
    wants = {w["id"]: w for w in listing.get("wants") or [] if w.get("id")}
    tiers = []
    for i, t in enumerate(raw_tiers[:SUGGESTED_TIERS]):
        items = []
        for it in t.get("items") or []:
            g = gives.get(it.get("giveId"))
            if not g:
                continue  # the sponsor doesn't give this: drop it
            item = {"giveId": g["id"], "label": g.get("label") or it.get("label") or "", "note": str(it.get("note") or "")[:200], "suggested": True}
            if g.get("unitValue"):
                qty = int(num(it.get("qty")) or 0) or int(num(g.get("maxQty")) // 2 or 1)
                if g.get("maxQty"):
                    qty = min(qty, int(num(g["maxQty"])))
                value = round(qty * num(g["unitValue"]))
                if g.get("max"):
                    value = min(value, round(num(g["max"])))
                item.update(qty=qty, value=value)
            else:
                value = num(it.get("value")) or num(g.get("value")) or num(g.get("max"))
                if g.get("max"):
                    value = min(value, num(g["max"]))
                item["value"] = round(value)
            if item["value"] > 0:
                items.append(item)
        if not items:
            continue
        returns, seen = [], set()
        for r in t.get("returns") or []:
            w = wants.get(r.get("wantId"))
            if not w or w["id"] in seen:
                continue
            seen.add(w["id"])
            returns.append({"wantId": w["id"], "label": w.get("label"), "qty": max(1, int(num(r.get("qty")) or 1)), "suggested": True})
        tiers.append({"id": f"t{len(tiers) + 1}", "name": (str(t.get("name") or "").strip() or f"Tier {i + 1}")[:40], "main": bool(t.get("main")), "items": items, "returns": returns})
    if not tiers:
        return []
    mains = [t for t in tiers if t["main"]]
    main = mains[0] if mains else max(tiers, key=tier_total)
    for t in tiers:
        t["main"] = t is main
    max_rule = next((x for x in listing.get("requirements") or [] if (x.get("rule") or {}).get("kind") == "maxTotal"), None)
    if max_rule:
        limit = num(max_rule["rule"]["value"])
        if not any(tier_total(t) <= limit for t in tiers):
            scale = limit / tier_total(main)
            small = {"id": f"t{len(tiers) + 1}", "name": "Smaller option", "main": False, "returns": [dict(r) for r in main["returns"][:2]], "items": []}
            for it in main["items"]:
                n = dict(it)
                if "qty" in n:
                    g = gives[n["giveId"]]
                    n["qty"] = max(1, int(n["qty"] * scale))
                    n["value"] = round(n["qty"] * num(g["unitValue"]))
                else:
                    n["value"] = math.floor(n["value"] * scale)
                if n["value"] > 0:
                    small["items"].append(n)
            if small["items"] and tier_total(small) <= limit:
                if len(tiers) >= SUGGESTED_TIERS:
                    tiers = [main] + [t for t in tiers if t is not main][: SUGGESTED_TIERS - 2]
                small["id"] = f"t{len(tiers) + 1}"
                tiers.append(small)
    tiers.sort(key=lambda t: (not t["main"], -tier_total(t)))
    for i, t in enumerate(tiers):
        t["id"] = f"t{i + 1}"
    return tiers


def clean_benefit(b: Any) -> dict | None:
    """One thing a package gives: what it is, an optional detail for this package ("Large", "5 seconds", "2 days") and
    an optional heading it sits under ("Phase II: Battle Zone"). Older events stored plain text."""
    if isinstance(b, str):
        b = {"label": b}
    if not isinstance(b, dict):
        return None
    label = re.sub(r"^[-•*·▪✓✔]\s*", "", str(b.get("label") or "").strip())[:160]
    if not label:
        return None
    detail = str(b.get("detail") or "").strip()[:60]
    group = str(b.get("group") or "").strip().rstrip(":")[:80]
    if detail.lower() in ("yes", "y", "✓", "✔", "x", "included", "true"):
        detail = ""
    return {"label": label, **({"detail": detail} if detail else {}), **({"group": group} if group else {})}


def benefit_text(b: Any) -> str:
    """A benefit as one line: 'Logo on recap videos (Large)'."""
    c = clean_benefit(b)
    return "" if not c else c["label"] + (f" ({c['detail']})" if c.get("detail") else "")


def clean_packages(raw: Any, currency: str | None = None) -> list[dict]:
    """The organizer's own packages, as stored on the event. Every deck is different, so each package can have:
    a price in any currency (or none: in-kind, or "price on request"), how many sponsors can take it (places; none = no
    limit), whether it's an add-on bought on top of another package, and what the sponsor gets, each with an optional
    detail and heading."""
    out, ids = [], set()
    for i, t in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
            continue
        price = num(t.get("price"))
        pid = str(t.get("id") or f"p{i + 1}")[:40]
        while pid in ids:
            pid += "x"
        ids.add(pid)
        benefits, seen = [], set()
        for b in t.get("benefits") or []:
            c = clean_benefit(b)
            key = c and (c["label"].lower(), c.get("group", "").lower())
            if c and key not in seen:
                seen.add(key)
                benefits.append(c)
        places = int(num(t.get("places"))) if num(t.get("places")) >= 1 else None
        kind = "in_kind" if t.get("kind") == "in_kind" else "cash"
        page = t["source"].get("page") if isinstance(t.get("source"), dict) else None
        out.append({"id": pid, "name": str(t["name"]).strip()[:60], "price": round(price, 2) if price > 0 else None,
                    "currency": currency_code(t.get("currency"), currency_code(currency)), "kind": kind, "places": min(places, 999) if places else None,
                    "addon": t.get("addon") is True, "benefits": benefits[:MAX_BENEFITS],
                    **({"note": str(t["note"]).strip()[:200]} if str(t.get("note") or "").strip() else {}),
                    **({"ai": True} if t.get("ai") is True else {}),
                    **({"source": {"page": int(page)}} if isinstance(page, (int, float)) and page else {})})
    return out[:MAX_TIERS]


def places_left(p: dict, taken: dict | None) -> int | None:
    return None if not p.get("places") else max(0, int(p["places"]) - int((taken or {}).get(p["id"], 0)))


def _same_thing(a: str, b: str) -> bool:
    """Whether a package's benefit (b) is the sponsor's want (a): it says everything the want says, or it's a shorter way
    to say it with at least two main words ("Logo" alone doesn't promise "Logo on the backdrop")."""
    skip = {"the", "and", "our", "your", "for", "with", "from", "into", "at", "on", "of", "in", "a", "an", "to"}
    words = lambda t: {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", str(t or "").lower()) if w not in skip and len(w) > 2}  # noqa: E731
    x, y = words(a), words(b)
    return bool(x and y) and (x <= y or (len(y) > 1 and y <= x))


def tiers_from_packages(packages: list[dict], raw_tiers: list[dict], listing: dict, event: dict, taken: dict | None = None) -> list[dict]:
    """The event's own packages as an ask to one sponsor. Names, prices and benefits are the organizer's, word for word.
    The model only chooses which of the sponsor's gives pay for each one, and code keeps those within the give's limits
    and adds up to the package's price: what the gives don't cover stays as an open line, so the total is never invented.
    A price in another currency is compared in dollars at an approximate rate; packages with no places left are left out."""
    by_name = {str(t.get("name") or "").strip().lower(): t for t in raw_tiers}
    wants = [w for w in listing.get("wants") or [] if w.get("id")]
    out = []
    for p in packages[:MAX_TIERS]:
        left_places = places_left(p, taken)
        if left_places == 0:
            continue
        raw = by_name.get(p["name"].lower())
        safe = enforce_tiers([{**raw, "main": True}], {**listing, "requirements": []}, event) if raw else []
        usd = to_usd(p.get("price"), p.get("currency")) if p.get("price") else None
        items, left = [], num(usd)
        priced = left > 0
        for it in safe[0]["items"] if safe else []:
            it = dict(it)
            if priced and it["value"] > left:
                unit = it["value"] / it["qty"] if it.get("qty") else 0
                if unit:
                    it["qty"] = int(left // unit)
                    it["value"] = round(it["qty"] * unit)
                else:
                    it["value"] = round(left)
            if it["value"] > 0:
                items.append(it)
                left -= it["value"]
        if priced and round(left) > 0:
            items.append({"giveId": None, "label": f"{p['name']} package" if not items else f"The rest of the {p['name']} package", "value": round(left), "own": True})
        elif not items:
            items.append({"giveId": None, "label": f"{p['name']} package" + (" (in kind)" if p.get("kind") == "in_kind" else ""), "value": 0, "own": True})
        returns, used = [], set()
        for b in p.get("benefits") or []:
            b = clean_benefit(b)
            if not b:
                continue
            w = next((w for w in wants if w["id"] not in used and _same_thing(w.get("label"), b["label"])), None)
            if w:
                used.add(w["id"])
            returns.append({"wantId": w["id"] if w else None, "label": b["label"], "qty": 1, **({"detail": b["detail"]} if b.get("detail") else {}),
                            **({"group": b["group"]} if b.get("group") else {}), **({} if w else {"own": True})})
        out.append({"id": p["id"], "name": p["name"], "main": False, "price": p.get("price"), "currency": p.get("currency") or "USD",
                    **({"priceUsd": usd} if usd is not None and (p.get("currency") or "USD") != "USD" else {}),
                    "kind": p.get("kind") or "cash", "places": p.get("places"), "placesLeft": left_places, "addon": bool(p.get("addon")),
                    **({"note": p["note"]} if p.get("note") else {}), "items": items, "returns": returns})
    if out:
        limit = next((num(r["rule"]["value"]) for r in listing.get("requirements") or [] if (r.get("rule") or {}).get("kind") == "maxTotal"), None)
        pool = [t for t in out if not t["addon"]] or out
        fits = [t for t in pool if limit is None or tier_total(t) <= limit]
        (max(fits, key=tier_total) if fits else min(pool, key=tier_total))["main"] = True
    return out


# ---------- listings ----------
def clean_rule(rule: dict | None) -> dict | None:
    if not rule or rule.get("kind") not in RULE_KINDS:
        return None
    k, v = rule["kind"], rule.get("value")
    if k == "city":
        vals = v if isinstance(v, list) else re.split(r",|\bor\b|\band\b", str(v or ""))
        cities = [c for c in (pick(x, CITIES) for x in vals) if c]
        return {"kind": "city", "value": sorted(set(cities), key=cities.index)} if cities else None
    if k in ("minGuests", "notice", "maxTotal", "wantsMost"):
        n = int(num(v))
        return {"kind": k, "value": n} if n > 0 else None
    if k == "need":
        words = [w.strip().lower() for w in re.split(r"[|,/]", str(v or "")) if w.strip()]
        words = [re.sub(r"[^\w\- ]", "", w) for w in words if len(w) <= 30]
        return {"kind": "need", "value": "|".join(dict.fromkeys(w for w in words if w))} if words else None
    return None


def rule_from_text(text: str) -> dict | None:
    """Plain requirements that code understands without AI: "500+ guests", "21 days' notice", "$2,500 or less"."""
    t = str(text or "")
    if m := re.search(r"(\d[\d,]*)\s*\+?\s*(?:or more\s+)?(?:guests|people|attendees|participants|runners|students)", t, re.I):
        return {"kind": "minGuests", "value": int(num(m[1]))}
    if m := re.search(r"(\d+)\s*\+?\s*days?'?\s*(?:notice|ahead|before)", t, re.I):
        return {"kind": "notice", "value": int(m[1])}
    if m := re.search(r"\$\s?(\d[\d,]*)\s*(?:or less|max|maximum|at most)|(?:up to|no more than|at most)\s*\$\s?(\d[\d,]*)", t, re.I):
        return {"kind": "maxTotal", "value": int(num(m[1] or m[2]))}
    cities = [c for c in CITIES if c != "Online" and re.search(rf"\b{re.escape(c)}\b", t, re.I)]
    if cities and re.search(r"\b(in|based in|held in|only)\b", t, re.I):
        return {"kind": "city", "value": cities}
    return None
