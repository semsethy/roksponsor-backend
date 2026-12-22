// Prints what the frontend's fit.js (a copy in tests/frontend_copy; copy it again when the frontend changes) says for every demo event × listing pair and every demo request, so
// tests/test_rules.py can check the Python rules give the same answers.
import { buildSeed } from "./frontend_copy/js/api/seed.js";
import { evaluate } from "./frontend_copy/js/lib/fit.js";
import { readFileSync } from "node:fs";

const seed = JSON.parse(readFileSync(new URL("./fixtures/seed.json", import.meta.url)));
void buildSeed;
const pairs = {}, requests = {};
for (const ev of seed.events) for (const l of seed.listings) {
  const e = evaluate(ev, l);
  pairs[`${ev.id}|${l.id}`] = { band: e.band, meets: e.meets, total: e.total, needMatch: e.needMatch, evidence: e.rows.map((r) => r.evidence) };
}
for (const r of seed.requests) {
  const ev = seed.events.find((e) => e.id === r.eventId), l = seed.listings.find((x) => x.id === r.listingId);
  const e = evaluate(ev, l, r);
  requests[r.id] = { band: e.band, meets: e.meets, total: e.total, evidence: e.rows.map((x) => x.evidence) };
}
const d = new Date();
console.log(JSON.stringify({ today: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`, pairs, requests }));
