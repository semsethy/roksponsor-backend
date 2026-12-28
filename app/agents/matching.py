"""Proactive matching: when an event is saved or a listing is published, find the good fits on the other side and tell
both people, without anyone searching.

    load ──► rank (rules + AI reasons, app/graphs/match.py) ──► similar (embeddings) ──► pick (code) ──► save ──► END

* Fit comes from code (rules.evaluate: the same checks as Find sponsors), so AI can't push a weak match.
* Similarity ("events like the ones this sponsor backs") breaks ties and is shown as a signal, never as the reason.
* Only Strong or Good fits where the event needs something the sponsor gives become suggestions; pairs that already
  have a request are skipped; each person gets at most MAX_NOTIFY new-suggestion notifications per run.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from .. import db, rules
from ..ai import gateway
from ..config import settings
from ..data import DbData
from ..graphs import match
from ..jobs import handler
from ..services.common import activity, notify

MAX_NOTIFY = 3


class State(TypedDict, total=False):
    mode: str            # "event" (an event changed) | "listing" (a listing changed)
    target_id: str
    target: dict
    ranked: list[dict]
    pairs: list[dict]
    picked: list[dict]
    saved: dict


def event_text(e: dict) -> str:
    return " ".join(str(x) for x in [e.get("name"), e.get("type"), e.get("description"), e.get("audience"), e.get("city"),
                                     " ".join(n.get("label", "") for n in e.get("needs") or []), " ".join(e.get("offers") or [])] if x)


def listing_text(l: dict) -> str:
    return " ".join(str(x) for x in [l.get("title"), l.get("about"), l.get("objective"), " ".join(g.get("label", "") for g in l.get("gives") or []),
                                     " ".join(w.get("label", "") for w in l.get("wants") or [])] if x)


async def vectors(kind: str, items: list[dict], text_of) -> dict[str, list[float]]:
    """Embeddings, cached in `embeddings` by content hash: only changed events and listings are embedded again."""
    if not items:
        return {}
    ids = [i["id"] for i in items]
    have = {r["owner_id"]: r for r in await db.all("select owner_id, content_hash, model, vec from embeddings where owner_kind = %s and owner_id = any(%s::uuid[])", (kind, ids))}
    out, todo = {}, []
    for i in items:
        h = hashlib.sha1(text_of(i).encode()).hexdigest()
        r = have.get(i["id"])
        if r and r["content_hash"] == h:
            out[i["id"]] = r["vec"]
        else:
            todo.append((i["id"], h, text_of(i)))
    if todo:
        model, vecs = await gateway.embed([t for _, _, t in todo])
        for (oid, h, _), v in zip(todo, vecs):
            out[oid] = v
            await db.run("""insert into embeddings (owner_kind, owner_id, model, content_hash, vec) values (%s, %s, %s, %s, %s)
                            on conflict (owner_kind, owner_id) do update set model = excluded.model, content_hash = excluded.content_hash,
                            vec = excluded.vec, updated_at = now()""", (kind, oid, model, h, v))
    return out


async def load(s: State) -> State:
    if s["mode"] == "event":
        row = await db.one("select org_id from events where id = %s and listed and not past and deleted_at is null and (start_date is null or start_date >= current_date)", (s["target_id"],))
    else:
        row = await db.one("select org_id from listings where id = %s and published", (s["target_id"],))
    if not row:
        return {"target": {}, "ranked": []}
    data = DbData(row["org_id"])
    target = await (data.get_event(s["target_id"]) if s["mode"] == "event" else data.get_listing(s["target_id"]))
    return {"target": target}


async def rank(s: State) -> State:
    if not s.get("target"):
        return {"ranked": []}
    data = DbData(s["target"]["orgId"])
    ranked = await (match.rank_listings(data, s["target_id"]) if s["mode"] == "event" else match.rank_events(data, s["target_id"]))
    return {"ranked": ranked}


async def similar(s: State) -> State:
    if not s.get("ranked"):
        return {"pairs": []}
    data = DbData(s["target"]["orgId"])
    others = await (data.published_listings() if s["mode"] == "event" else data.open_events())
    by_id = {o["id"]: o for o in others}
    pairs = []
    for r in s["ranked"]:
        o = by_id.get(r["id"])
        if not o:
            continue
        ev, l = (s["target"], o) if s["mode"] == "event" else (o, s["target"])
        e = rules.evaluate(ev, l)
        pairs.append({**r, "event": ev, "listing": l, "e": e})
    evs = {p["event"]["id"]: p["event"] for p in pairs}
    ls = {p["listing"]["id"]: p["listing"] for p in pairs}
    ev_vec = await vectors("event", list(evs.values()), event_text)
    l_vec = await vectors("listing", list(ls.values()), listing_text)
    for p in pairs:
        p["similarity"] = round(gateway.cosine(ev_vec.get(p["event"]["id"], []), l_vec.get(p["listing"]["id"], [])), 3)
    return {"pairs": pairs}


async def pick(s: State) -> State:
    picked = []
    for p in s.get("pairs") or []:
        e = p["e"]
        score = min(100, round(rules.rank_score(e)))
        if p["band"] not in ("Strong", "Good") or e["needMatch"] <= 0 or score < settings.suggest_min_score:
            continue
        if await db.val("select 1 from requests where event_id = %s and listing_id = %s and status <> 'withdrawn'", (p["event"]["id"], p["listing"]["id"])):
            continue
        picked.append({**p, "score": score})
    picked.sort(key=lambda p: (-p["score"], -p["similarity"]))
    return {"picked": picked}


async def save(s: State) -> State:
    new_for: dict[str, list[dict]] = {}
    for p in s.get("picked") or []:
        ev, l, e = p["event"], p["listing"], p["e"]
        for kind, org_id, reason_mode in (("listing_for_event", ev["orgId"], "listings"), ("event_for_listing", l["orgId"], "events")):
            same_side = (kind == "listing_for_event") == (s["mode"] == "event")
            reason = p["reason"] if same_side else match.code_reason(ev, l, e, reason_mode)
            row = await db.one(
                """insert into suggestions (org_id, kind, event_id, listing_id, score, band, similarity, reasons)
                   values (%s, %s, %s, %s, %s, %s, %s, %s)
                   on conflict (org_id, event_id, listing_id) do update set score = excluded.score, band = excluded.band,
                     similarity = excluded.similarity, reasons = excluded.reasons, updated_at = now()
                   returning id, (xmax = 0) as inserted, status""",
                (org_id, kind, ev["id"], l["id"], p["score"], p["band"], p["similarity"], db.J([reason])))
            if row["inserted"]:
                new_for.setdefault(org_id, []).append({"kind": kind, "event": ev, "listing": l, "band": p["band"], "id": row["id"]})
                await activity("suggestion_made", org_id=org_id, ref_id=row["id"], data={"kind": kind, "score": p["score"], "band": p["band"], "similarity": p["similarity"]})
    for org_id, items in new_for.items():
        for it in items[:MAX_NOTIFY]:
            if it["kind"] == "listing_for_event":
                sp = it["listing"]["org"].get("name")
                await notify(org_id, f"New match for {it['event']['name']}: {sp} ({it['band'].lower()} fit).", f"#/listing/{it['listing']['id']}?event={it['event']['id']}")
            else:
                await notify(org_id, f"An event fits your listing: {it['event']['name']} ({it['band'].lower()} fit).", f"#/event/{it['event']['id']}")
    return {"saved": {o: len(v) for o, v in new_for.items()}}


def build():
    g = StateGraph(State)
    for name, fn in (("load", load), ("rank", rank), ("similar", similar), ("pick", pick), ("save", save)):
        g.add_node(name, fn)
    g.set_entry_point("load")
    for a, b in (("load", "rank"), ("rank", "similar"), ("similar", "pick"), ("pick", "save")):
        g.add_edge(a, b)
    g.add_edge("save", END)
    return g.compile()


graph = build()


@handler("match_event")
async def match_event(payload: dict) -> Any:
    out = await graph.ainvoke({"mode": "event", "target_id": payload["event_id"]})
    return {"picked": len(out.get("picked") or []), "new": out.get("saved")}


@handler("match_listing")
async def match_listing(payload: dict) -> Any:
    out = await graph.ainvoke({"mode": "listing", "target_id": payload["listing_id"]})
    return {"picked": len(out.get("picked") or []), "new": out.get("saved")}


__all__ = ["graph", "match_event", "match_listing", "json"]
