/* js/lib/util.js: small helpers shared by every screen. */

export const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const attr = esc;
export const num = (v) => Number(String(v == null ? "" : v).replace(/[^\d.-]/g, "")) || 0;
export const money = (n) => "$" + Math.round(num(n)).toLocaleString("en-US");
export const int = (n) => Math.round(num(n)).toLocaleString("en-US");
export const uid = (p = "") => p + (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").slice(0, 12) : Math.random().toString(36).slice(2, 14));
export const token = (n = 32) => { const a = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"; const b = crypto.getRandomValues(new Uint8Array(n)); return [...b].map((x) => a[x % a.length]).join(""); };
export const clone = (x) => (x == null ? x : JSON.parse(JSON.stringify(x)));
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const plural = (n, one, many = one + "s") => `${int(n)} ${n === 1 ? one : many}`;
export const joinAnd = (list) => { const l = list.filter(Boolean); return l.length <= 1 ? l.join("") : l.slice(0, -1).join(", ") + " and " + l[l.length - 1]; };
export const lcFirst = (s) => (!s || /^\S*[a-z][A-Z]/.test(s) || /^[A-Z]{2}/.test(s) ? s : s[0].toLowerCase() + s.slice(1)); // keeps brand names (GrabCar) and acronyms
export const ucFirst = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/* ---------- dates (ISO yyyy-mm-dd for event days, ms timestamps for activity) ---------- */
const DAY = 86400000;
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
export const parseDay = (iso) => { if (!iso) return null; const [y, m, d] = String(iso).split("-").map(Number); return y ? new Date(y, (m || 1) - 1, d || 1) : null; };
export const today0 = () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d; };
export const daysUntil = (iso) => { const d = parseDay(iso); return d ? Math.round((d - today0()) / DAY) : null; };
export const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const addDays = (n) => isoDay(new Date(today0().getTime() + n * DAY));
export const daysAgo = (n) => Date.now() - n * DAY;
/* "Sat–Sun 13–14 Feb 2027", "Sat 13 Feb 2027", "27 Feb – 7 Mar 2027" */
export function fmtRange(start, end, { weekday = true, year = true } = {}) {
  const a = parseDay(start), b = parseDay(end);
  if (!a) return "Dates not fixed yet";
  const y = year ? " " + a.getFullYear() : "";
  if (!b || +a === +b) return `${weekday ? WD[a.getDay()] + " " : ""}${a.getDate()} ${MON[a.getMonth()]}${y}`;
  if (a.getMonth() === b.getMonth() && (b - a) / DAY <= 3) return `${weekday ? WD[a.getDay()] + "–" + WD[b.getDay()] + " " : ""}${a.getDate()}–${b.getDate()} ${MON[a.getMonth()]}${y}`;
  return `${a.getDate()} ${MON[a.getMonth()]} – ${b.getDate()} ${MON[b.getMonth()]}${year ? " " + b.getFullYear() : ""}`;
}
export const fmtShort = (start, end) => fmtRange(start, end, { weekday: false, year: false });
export const fmtDay = (iso) => { const d = parseDay(iso); return d ? `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}` : ""; };
export const fmtTs = (ts) => { const d = new Date(ts); return `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}`; };
export const fmtMonth = (ts) => { const d = new Date(ts); return `${["January","February","March","April","May","June","July","August","September","October","November","December"][d.getMonth()]} ${d.getFullYear()}`; };
export function ago(ts) {
  if (!ts) return "";
  const d0 = new Date(ts); d0.setHours(0, 0, 0, 0);
  const n = Math.round((today0() - d0) / DAY);
  if (n <= 0) { const m = Math.round((Date.now() - ts) / 60000); return m < 2 ? "just now" : m < 60 ? `${m} min ago` : "today"; }
  if (n === 1) return "yesterday";
  if (n < 30) return `${n} days ago`;
  return fmtTs(ts);
}
export const ageDays = (ts) => Math.floor((Date.now() - ts) / DAY);

/* ---------- DOM ---------- */
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
export function on(root, type, selector, fn) {
  root.addEventListener(type, (e) => { const t = e.target.closest(selector); if (t && root.contains(t)) fn(e, t); });
}
export const qs = () => new URLSearchParams((location.hash.split("?")[1]) || "");
export const fileSize = (bytes) => (bytes > 1e6 ? (bytes / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(bytes / 1e3)) + " KB");
export async function copyText(t) { try { await navigator.clipboard.writeText(t); return true; } catch { return false; } }
