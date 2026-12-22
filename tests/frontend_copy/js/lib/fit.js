/* js/lib/fit.js: the rules that decide the checks. Plain code, not AI: the same event and listing always give
   the same answer, and every check carries its evidence. AI only writes the reasons around these results.
   Requirement rows (listing.requirements[]):
     { id, label, type: "rule", rule: { kind: "city"|"minGuests"|"notice"|"maxTotal"|"need"|"wantsMost", value } }
     { id, label, type: "yes_no"|"number"|"choice"|"text", options?, min?, accept? }   ← dynamic, answered by the organizer */
import { daysUntil, int, money, num } from "./util.js";

export const eventText = (ev) => [ev.description, ...(ev.needs || []).filter((n) => n.on !== false).map((n) => n.label)].join(". ");

/* the sentence of the event that matches a pattern, for quoting */
export function quoteFor(ev, pattern) {
  const re = new RegExp(pattern, "i");
  const sentences = [...String(ev.description || "").split(/(?<=[.!?])\s+/), ...(ev.needs || []).filter((n) => n.on !== false).map((n) => n.label)];
  const hit = sentences.find((s) => re.test(s));
  if (!hit) return "";
  const clause = hit.split(/,\s+(?:so|and|but)\s+/i).find((c) => re.test(c)) || hit;
  return clause.replace(/[.\s]+$/, "").replace(/^(So|And)\s+/i, "");
}

/* the cheapest other tier in a request, if any */
const altOf = (req) => { const t = (req.tiers || []).filter((x) => !x.main).map((x) => ({ name: x.name, total: (x.items || []).reduce((s, i) => s + num(i.value), 0) })).sort((a, b) => a.total - b.total)[0]; return t && t.total ? t : null; };
function checkRule(r, ev, req, listing) {
  const v = r.rule.value;
  switch (r.rule.kind) {
    case "city": return { ok: v.includes(ev.city), evidence: ev.city || "No city given" };
    case "minGuests": return { ok: num(ev.guests) >= v, evidence: ev.guests ? `${int(ev.guests)} expected` : "Guests not given" };
    case "notice": { const d = daysUntil(ev.start); return { ok: d != null && d >= v, evidence: d == null ? "Dates not fixed" : d < 0 ? "Already happened" : `${d} days away` }; }
    case "need": { const q = quoteFor(ev, v); return { ok: !!q, evidence: q ? `“${q}”` : "Not mentioned in the event" }; }
    case "maxTotal": {
      if (!req) return null;
      const t = requestTotal(req), over = t - v;
      return { ok: over <= 0, warn: over > 0, evidence: over <= 0 ? `Asks ${money(t)}` : `Asks ${money(t)}: ${money(over)} over.${altOf(req) ? ` Their “${altOf(req).name}” tier is ${money(altOf(req).total)}.` : ""}` };
    }
    case "wantsMost": {
      const starred = (listing.wants || []).filter((w) => w.starred);
      if (!starred.length) return null;
      const got = req
        ? starred.filter((w) => (req.returns || []).some((x) => x.wantId === w.id && x.on !== false)).length
        : starred.filter((w) => w.match && (ev.offers || []).some((o) => new RegExp(w.match, "i").test(o))).length;
      if (!req && !(ev.offers || []).length) return null;
      return { ok: got >= Math.min(v || starred.length, starred.length), evidence: got === starred.length ? `Offers all ${starred.length}` : `Offers ${got} of ${starred.length}` };
    }
    default: return null;
  }
}
function checkAnswer(r, req) {
  const a = req && req.answers ? req.answers[r.id] : undefined;
  if (a == null || a === "") return { ok: null, evidence: "Not answered" };
  if (r.type === "yes_no") return { ok: a === "yes", evidence: a === "yes" ? "Yes" : "No" };
  if (r.type === "number") return { ok: r.min == null || num(a) >= r.min, evidence: int(a) };
  if (r.type === "choice") return { ok: !r.accept || r.accept.includes(a), evidence: a };
  return { ok: null, warn: true, evidence: `“${String(a).slice(0, 120)}”` }; // free text: a person checks it
}

/* Checks an event (and optionally a request) against a listing.
   Returns { rows: [{req, ok, warn, evidence}], meets, total, misses, band, needMatch } */
export function evaluate(ev, listing, req = null) {
  const rows = [];
  for (const r of listing.requirements || []) {
    let res;
    if (r.type === "rule") res = checkRule(r, ev, req, listing);
    else res = req ? checkAnswer(r, req) : null; // dynamic requirements are answered in the request
    if (res) rows.push({ req: r, ...res });
  }
  const counted = rows.filter((x) => x.ok !== null);
  const meets = counted.filter((x) => x.ok).length, total = counted.length;
  const misses = rows.filter((x) => x.ok === false);
  const needMatch = matchedGives(ev, listing).length;
  const gap = total - meets;
  const band = gap === 0 && needMatch ? "Strong" : gap <= 1 && (needMatch || gap === 0) ? "Good" : "Partial";
  return { rows, meets, total, misses, band, needMatch };
}

/* which of the listing's gives answer one of the event's needs */
export function matchedGives(ev, listing) {
  const text = eventText(ev);
  return (listing.gives || []).filter((g) => g.match && new RegExp(g.match, "i").test(text));
}

export const requestTotal = (req) => (req.items || []).reduce((s, i) => s + num(i.value), 0);
export const bandLabel = (band) => (band === "Strong" ? "Strong fit" : band === "Good" ? "Good fit" : "Partial fit");
export const bandClass = (band) => (band === "Strong" ? "fit-strong" : band === "Good" ? "fit-good" : "fit-partial");
export const rankScore = (e) => (e.total ? (e.meets / e.total) * 100 : 50) + e.needMatch * 8;
