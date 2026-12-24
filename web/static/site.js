"use strict";
const $ = (s, r = document) => r.querySelector(s);
/** Build an element. Text always goes through textContent, so place names can never become markup. */
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k === "class" ? (n.className = v) : k.startsWith("on") ? n.addEventListener(k.slice(2), v) : n.setAttribute(k, v);
  n.append(...kids.filter((k) => k != null));
  return n;
}
async function api(path, body, headers = {}) {
  let res;
  try {
    res = await fetch(path, body === undefined ? { headers } : { method: "POST", headers: { "content-type": "application/json", ...headers }, body: typeof body === "string" ? body : JSON.stringify(body) });
  } catch { throw new Error("Couldn’t reach the server. Check your connection and try again."); }
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(data?.error?.message || `The server answered ${res.status}. Try again in a moment.`);
  return data;
}
function makeMap(node, opts = {}) {
  const map = L.map(node, { minZoom: 5, maxZoom: 18, attributionControl: false, ...opts }).setView([10.7745, 106.697], 14);
  L.tileLayer("/tiles/{z}/{x}/{y}.png", { tileSize: 256, maxZoom: 18, bounds: [[7.5, 101.5], [24, 117.5]] }).addTo(map);
  return map;
}
const pin = (n) => L.divIcon({ className: "pin", html: String(Number(n)), iconSize: [26, 24] });
const safeUrl = (u) => { try { const x = new URL(u); return /^https?:$/.test(x.protocol) ? x.href : null; } catch { return null; } };
async function newKey(label) { return (await api("/v1/keys", { label })).api_key; }
function trim(o) {      // readable subset for the examples on the home page
  const r = structuredClone(o); delete r.request_id; return r;
}
