// database/seed/seed.mjs: puts the demo accounts and data into Supabase. The data is a copy of the frontend's
// public/js/api/seed.js (in demo/js/…); copy it again if you change the demo data there.
//   node database/seed/seed.mjs            → creates the demo users (password demo1234) and upserts every demo row
//   node database/seed/seed.mjs --reset    → deletes the demo rows first (only rows marked demo)
//   node database/seed/seed.mjs --sql      → prints the data as SQL instead (used by the tests; users not included)
// Needs SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (from .env or the environment). Run schema.sql first.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const envFile = path.join(here, "..", "..", ".env");
if (fs.existsSync(envFile)) for (const l of fs.readFileSync(envFile, "utf8").split("\n")) { const m = /^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$/.exec(l); if (m && !l.trim().startsWith("#") && !(m[1] in process.env)) process.env[m[1]] = m[2].replace(/\s+#.*$/, ""); }

const { buildSeed } = await import(pathToFileURL(path.join(here, "demo/js/api/seed.js")).href);
const { DEMO } = await import(pathToFileURL(path.join(here, "demo/js/config.js")).href);

/* stable UUIDs from the seed's short ids, so running the seed twice updates the same rows */
export const uuid = (id) => { const h = crypto.createHash("sha1").update("roksponsor:" + id).digest("hex"); return `${h.slice(0, 8)}-${h.slice(8, 12)}-5${h.slice(13, 16)}-a${h.slice(17, 20)}-${h.slice(20, 32)}`; };
const iso = (t) => (t ? new Date(t).toISOString() : null);

export function buildRows(s = buildSeed()) {
  const U = (id) => uuid(id);
  const users = s.users.map((u) => ({ id: U(u.id), email: u.email, name: u.name, key: u.id }));
  const orgs = s.orgs.map((o) => ({
    id: U(o.id), kind: o.kind, name: o.name, short: o.short || o.name, mark: o.mark, color: o.color, kind_label: o.kindLabel || null, size: o.size || null,
    city: o.city || null, about: o.about || null, cover: o.cover || null, reply_days: o.replyDays ?? null, delivered: o.delivered || 0,
    policy: o.policy ? { ...o.policy, uploadedAt: o.policy.uploadedAt || null } : null, contact_public: { name: o.contact?.name || "", role: o.contact?.role || "" },
    team: o.team || [], desk_status: o.desk?.status || "none", desk_group_name: o.desk?.groupName || null, desk_connected_at: iso(o.desk?.connectedAt),
    desk_chat_id: null, demo: true, created_at: iso(o.createdAt) || new Date().toISOString(),
  }));
  // a demo desk has no real Telegram group behind it: show it as connected, but the bot can't post there
  const org_contacts = s.orgs.map((o) => ({ org_id: U(o.id), telegram: o.contact?.telegram || null, phone: o.contact?.phone || null, email: o.contact?.email || null }));
  const profiles = s.users.map((u) => ({
    id: U(u.id), org_id: U(u.orgId), role: u.role, name: u.name, email: u.email, currency: u.currency || "USD", telegram_username: u.telegram?.username || null,
    telegram_linked: false, phone: u.telegram?.phone || null, demo: true, demo_key: u.id,
  }));
  const listings = s.listings.map((l) => ({
    id: U(l.id), org_id: U(l.orgId), title: l.title || "", about: l.about || null, objective: l.objective || null, closes_days: l.closes || 30,
    published: !!l.published, published_at: l.published ? iso(l.updatedAt) : null, gives: l.gives || [], wants: l.wants || [],
    requirements: l.requirements || [], criteria: l.criteria || [], tiers: l.tiers || [], past: l.past || [], demo: true,
  }));
  const listing_budgets = s.listings.filter((l) => l.budget).map((l) => ({ org_id: U(l.orgId), period: l.budget.period, cash: l.budget.cash, inkind: l.budget.inkind, since: iso(l.budget.since) }));
  const events = s.events.map((e) => ({
    id: U(e.id), org_id: U(e.orgId), name: e.name, type: e.type || null, description: e.description || null, city: e.city || null, venue: e.venue || null,
    date_kind: e.dateKind || "one", start_date: e.start || null, end_date: e.end || null, guests: e.guests ?? null, guests_last: e.guestsLast ?? null,
    audience: e.audience || null, age: e.age || null, cover: e.cover || null, needs: e.needs || [], offers: e.offers || [], proposal: e.proposal || null,
    fields: e.fields || {}, extra: e.extra || [], photos: e.photos || [], listed: e.listed !== false, past: !!e.past, demo: true, created_at: iso(e.createdAt),
  }));
  const requests = [], request_contacts = [], request_status_history = [];
  for (const r of s.requests) {
    requests.push({
      id: U(r.id), event_id: U(r.eventId), listing_id: U(r.listingId), org_id: U(r.orgId), sponsor_org_id: U(r.sponsorOrgId), status: r.status,
      tiers: r.tiers || [], items: r.items || [], returns: r.returns || [], answers: r.answers || {}, currency: r.currency || "USD", note: r.note || "",
      files: r.files || [], paid_fc: r.paidFc || 0, refunded: !!r.refunded, talk_mode: r.talkMode || null, agreed: r.agreed || null, report: r.report || null,
      decline: r.decline || null, rules_snapshot: s.listings.find((l) => l.id === r.listingId)?.requirements || [], demo: true,
      created_at: iso(r.createdAt), updated_at: iso(r.updatedAt),
    });
    request_contacts.push({ request_id: U(r.id), telegram: r.telegram || null, phone: r.phone || null });
    let prev = null;
    for (const h of r.history || []) {
      request_status_history.push({ request_id: U(r.id), from_status: prev, to_status: h.to, by_side: ["organizer", "sponsor"].includes(h.by) ? h.by : "system", source: h.source || "web", note: h.note || null, at: iso(h.at) });
      prev = h.to;
    }
  }
  const wallets = [], credit_ledger = [], billing = [], invoices = [];
  for (const [orgId, w] of Object.entries(s.wallets || {})) {
    wallets.push({ org_id: U(orgId), fc: w.fc });
    for (const l of [...(w.ledger || [])].reverse()) credit_ledger.push({ org_id: U(orgId), n: l.n, balance: l.bal, text: l.text, at: iso(l.at) });
  }
  for (const [orgId, b] of Object.entries(s.billing || {})) {
    billing.push({ org_id: U(orgId), plan: b.plan, next_plan: b.next || null, renews_on: b.renews || null });
    for (const i of b.invoices || []) invoices.push({ org_id: U(orgId), plan: i.plan, amount: i.amount, status: "paid", payment_ref: "simulated", at: new Date(i.at).toISOString() });
  }
  const invites = (s.invites || []).map((i) => ({ id: U(i.id), event_id: U(i.eventId), sponsor_org_id: U(i.sponsorOrgId), at: iso(i.at) }));
  const notifications = (s.notifications || []).map((n) => ({ org_id: U(n.orgId), text: n.text, href: n.href || null, read: !!n.read, telegram_sent: true, at: iso(n.at) }));
  // order matters (foreign keys)
  return { users, tables: { orgs, org_contacts, profiles, listings, listing_budgets, events, requests, request_contacts, request_status_history, wallets, credit_ledger, billing, invoices, invites, notifications } };
}

const KEYS = { orgs: "id", org_contacts: "org_id", profiles: "id", listings: "id", listing_budgets: "org_id", events: "id", requests: "id", request_contacts: "request_id", wallets: "org_id", billing: "org_id", invites: "id" };
const APPEND = new Set(["invoices", "request_status_history", "credit_ledger", "notifications"]); // replaced, not upserted

function sqlValue(v) {
  if (v == null) return "null";
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  if (typeof v === "object") return `'${JSON.stringify(v).replace(/'/g, "''")}'::jsonb`;
  return `'${String(v).replace(/'/g, "''")}'`;
}
export function toSql({ tables }, { withUsers = false } = {}) {
  const out = ["begin;"];
  // plain Postgres (docker compose, tests): auth.users rows so profiles can point at them. Supabase gets real users from push().
  if (withUsers) for (const p of tables.profiles) out.push(`insert into auth.users (id, email) values ('${p.id}', ${sqlValue(p.email)}) on conflict (id) do nothing;`);
  const demoOrgs = tables.orgs.map((o) => `'${o.id}'`).join(",");
  out.push(`delete from request_status_history where request_id in (select id from requests where org_id in (${demoOrgs}) or sponsor_org_id in (${demoOrgs}));`);
  out.push(`delete from credit_ledger where org_id in (${demoOrgs});`, `delete from invoices where org_id in (${demoOrgs});`, `delete from notifications where org_id in (${demoOrgs});`);
  for (const [t, rows] of Object.entries(tables)) {
    for (const r of rows) {
      const cols = Object.keys(r);
      const conflict = KEYS[t] ? ` on conflict (${KEYS[t]}) do update set ${cols.filter((c) => c !== KEYS[t]).map((c) => `${c} = excluded.${c}`).join(", ")}` : "";
      const vals = cols.map((c) => (["needs", "offers", "gives", "wants", "requirements", "criteria", "tiers", "past", "team", "items", "returns", "files", "photos", "extra", "rules_snapshot"].includes(c) && Array.isArray(r[c]) ? `'${JSON.stringify(r[c]).replace(/'/g, "''")}'::jsonb` : sqlValue(r[c])));
      out.push(`insert into ${t} (${cols.join(", ")}) values (${vals.join(", ")})${conflict};`);
    }
  }
  out.push("commit;");
  return out.join("\n");
}

async function api(pathname, init = {}) {
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  const r = await fetch(`${process.env.SUPABASE_URL}${pathname}`, { ...init, headers: { apikey: key, ...(key.startsWith("sb_") ? {} : { Authorization: `Bearer ${key}` }), "content-type": "application/json", ...(init.headers || {}) } });
  const text = await r.text();
  const body = text ? JSON.parse(text) : null;
  if (!r.ok) throw new Error(`${pathname}: ${r.status} ${text.slice(0, 300)}`);
  return body;
}

async function push(rows, { reset }) {
  if (!process.env.SUPABASE_URL || !process.env.SUPABASE_SERVICE_ROLE_KEY) throw new Error("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY (in .env or the environment).");
  const ids = rows.tables.orgs.map((o) => o.id).join(",");
  if (reset) {
    console.log("Removing old demo rows…");
    await api(`/rest/v1/orgs?demo=is.true`, { method: "DELETE" });
  }
  // auth users: created with a confirmed email and the shared demo password; existing ones are found by email
  const existing = new Map();
  for (let page = 1; page < 20; page++) {
    const r = await api(`/auth/v1/admin/users?page=${page}&per_page=200`);
    const list = r.users || [];
    list.forEach((u) => existing.set(u.email.toLowerCase(), u.id));
    if (list.length < 200) break;
  }
  const idMap = new Map();
  for (const u of rows.users) {
    let id = existing.get(u.email.toLowerCase());
    if (!id) id = (await api("/auth/v1/admin/users", { method: "POST", body: JSON.stringify({ email: u.email, password: DEMO.password, email_confirm: true, user_metadata: { name: u.name, demo: true } }) })).id;
    idMap.set(u.id, id);
  }
  rows.tables.profiles = rows.tables.profiles.map((p) => ({ ...p, id: idMap.get(p.id) }));
  await api(`/rest/v1/request_status_history?request_id=in.(${rows.tables.requests.map((r) => r.id).join(",")})`, { method: "DELETE" });
  await api(`/rest/v1/credit_ledger?org_id=in.(${ids})`, { method: "DELETE" });
  await api(`/rest/v1/notifications?org_id=in.(${ids})`, { method: "DELETE" });
  await api(`/rest/v1/invoices?org_id=in.(${ids})`, { method: "DELETE" });
  for (const [t, list] of Object.entries(rows.tables)) {
    if (!list.length) continue;
    const q = KEYS[t] ? `?on_conflict=${KEYS[t]}` : "";
    await api(`/rest/v1/${t}${q}`, { method: "POST", headers: { Prefer: (APPEND.has(t) ? "" : "resolution=merge-duplicates,") + "return=minimal" }, body: JSON.stringify(list) });
    console.log(`  ${t}: ${list.length}`);
  }
  console.log(`Done. Demo accounts use the password "${DEMO.password}" (e.g. sokha@demo.roksponsor.app, grab@demo.roksponsor.app).`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const rows = buildRows();
  if (process.argv.includes("--sql")) process.stdout.write(toSql(rows, { withUsers: process.argv.includes("--with-users") }) + "\n");
  else await push(rows, { reset: process.argv.includes("--reset") }).catch((e) => { console.error(e.message); process.exit(1); });
}
