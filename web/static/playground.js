"use strict";
const map = makeMap("map"), layer = L.layerGroup().addTo(map), out = $("#out"), raw = $("#raw");
let mode = "search", ticket = 0;
const STATUS = { likely_open: "Likely open", closed: "Closed", unknown: "Unknown", not_found: "Not found" };
const line = (a) => [a.street, a.former_district, a.ward, a.province].filter(Boolean).join(", ");
const links = (list, scheme) => el("span", {}, ...list.flatMap((v, i) => { const u = scheme ? scheme + v.replace(/[^\w+@.-]/g, "") : safeUrl(v); return [i ? ", " : "", u ? el("a", { href: u, rel: "noopener nofollow", target: scheme ? "_self" : "_blank" }, v) : v]; }));
function details(p) {
  const d = el("dl", { class: "kv" }), add = (k, v) => v && d.append(el("dt", {}, k), el("dd", {}, v));
  add("Address", line(p.address)); add("Category", p.category?.replaceAll("_", " "));
  if (p.phones.length) add("Phone", links(p.phones, "tel:"));
  if (p.websites.length) add("Website", links(p.websites));
  if (p.emails.length) add("Email", links(p.emails, "mailto:"));
  if (p.socials.length) add("Social", links(p.socials));
  add("Confidence", `${p.existence_confidence} that it exists`);
  add("Source", p.sources.map((s) => `${s.dataset}, ${s.updated}`).join("; "));
  return d;
}
function drawSearch(r) {
  const i = r.interpreted, said = [];
  if (i.categories.length) said.push(i.categories[0].replaceAll("_", " "));
  if (i.text) said.push(`“${i.text}”`);
  if (i.area) said.push(`in ${i.area.name}`);
  if (i.near) said.push(`near ${i.near.name}`);
  out.replaceChildren(el("p", { class: "note", style: "margin-top:1rem" }, said.length ? "Read as: " + said.join(", ") : ""), ...r.warnings.map((w) => el("p", { class: "warn" }, w)));
  if (r.relaxed) out.append(el("p", { class: "warn" }, "Nothing matched every word, so these match some of them."));
  if (!r.results.length) return void out.append(el("p", {}, "No places found. Try fewer words, or a wider area."));
  const list = el("ol", { class: "hits" }), pts = [];
  r.results.forEach((p, n) => {
    const at = [p.location.lat, p.location.lng]; pts.push(at);
    const box = el("div", { hidden: "" }, details(p));
    const b = el("button", { class: "hit", type: "button", "aria-expanded": "false" }, el("span", { class: "num" }, String(n + 1)),
      el("span", {}, el("b", {}, p.name), el("small", {}, line(p.address)), el("small", {}, [p.category?.replaceAll("_", " "), p.distance_m != null ? `${p.distance_m.toLocaleString("en-US")} m away` : null].filter(Boolean).join(", "))));
    const open = () => { const o = box.hidden; box.hidden = !o; b.setAttribute("aria-expanded", String(o)); if (o) map.panTo(at); };
    b.addEventListener("click", open);
    L.marker(at, { icon: pin(n + 1), title: p.name, alt: p.name }).on("click", () => { if (box.hidden) open(); b.scrollIntoView({ block: "center" }); }).addTo(layer);
    list.append(el("li", {}, b, box));
  });
  out.append(list);
  if (!$("#here").checked) map.fitBounds(pts, { padding: [50, 50], maxZoom: 17 });
}
const WEB = { live: "the site is up", parked: "the domain is parked or for sale", domain_gone: "the domain no longer exists", page_missing: "the page is missing",
  blocked: "the site doesn’t allow automated checks", unreachable: "the site didn’t answer", not_checkable: "no website of its own on record", not_checked: "not checked, try again" };
function webCheck(v) {
  const s = v.signals || {}, more = v.result !== "live" ? "" : s.closed_notice ? " and shows a closing notice" : s.names_business || s.phone_on_page ? " and names this business" : ", but doesn’t clearly name this business";
  return (WEB[v.result] || v.result) + more + (v.checked_at ? `. Checked ${v.checked_at.slice(0, 10)}.` : ".");
}
function drawRecord(r) {
  if (mode === "validate") {
    out.replaceChildren(el("h2", { class: "st " + r.status, style: "margin-top:1.4rem" }, STATUS[r.status]));
    if (r.place) {
      out.append(el("p", {}, el("b", {}, r.place.name), `, match score ${r.match.score}`), details(r.place));
      if (r.verification) out.append(el("p", { class: "note" }, "Website check: " + webCheck(r.verification)));
      L.marker([r.place.location.lat, r.place.location.lng], { icon: pin(1), title: r.place.name }).addTo(layer);
      map.setView([r.place.location.lat, r.place.location.lng], 16);
    } else out.append(el("p", {}, "No record matches well enough. This doesn’t prove the business doesn’t exist."), r.closest ? el("p", { class: "note" }, `Closest name: ${r.closest.name} (score ${r.closest.score})`) : null);
  } else if (!r.matched) out.replaceChildren(el("h2", { class: "st not_found", style: "margin-top:1.4rem" }, "Not found"), el("p", {}, "No record matches well enough, so nothing was filled in."));
  else {
    const d = el("dl", { class: "kv" });
    for (const [k, a] of Object.entries(r.attributes)) {
      const v = a.value;
      d.append(el("dt", {}, k[0].toUpperCase() + k.slice(1)), el("dd", {}, k === "address" ? line(v) : k === "coordinates" ? `${v.lat}, ${v.lng}` : Array.isArray(v) ? links(v, k === "phone" ? "tel:" : k === "email" ? "mailto:" : null) : String(v)));
    }
    out.replaceChildren(el("h2", { style: "margin-top:1.4rem" }, r.name), d, r.missing.length ? el("p", { class: "note" }, "Not in the data: " + r.missing.join(", ")) : "");
    const c = r.attributes.coordinates?.value;
    if (c) { L.marker([c.lat, c.lng], { icon: pin(1), title: r.name }).addTo(layer); map.setView([c.lat, c.lng], 16); }
  }
}
const words = (s) => (s[0].toUpperCase() + s.slice(1)).replaceAll("_", " ").replace("500m", "within 500 m").replace("300m", "within 300 m");
const far = (m) => m >= 1000 ? (m / 1000).toFixed(1) + " km" : m + " m";
function siteValue(k, f) {
  const v = f.value;
  if (f.status !== "ok") return "None mapped";
  if (k === "land_cover_mix_500m") return Object.entries(v).map(([c, x]) => `${words(c)} ${Math.round(x * 100)}%`).join(", ");
  if (k === "places_500m") return `${v.total.toLocaleString("en-US")} (${Object.entries(v.by_group).slice(0, 3).map(([c, n]) => `${words(c).toLowerCase()} ${n}`).join(", ")})`;
  if (v && typeof v === "object") return [v.name || words(v.class), v.distance_m != null ? far(v.distance_m) + " away" : null, v.voltage ? v.voltage.split(";").map((x) => /^\d+$/.test(x) ? x / 1000 + " kV" : x).join(", ") : null].filter(Boolean).join(", ");
  return f.unit ? `${v} ${f.unit}` : k === "land_cover" ? words(v) : String(v);
}
function drawSite(r) {
  const at = [r.location.lat, r.location.lng], d = el("dl", { class: "kv" });
  for (const [k, f] of Object.entries(r.fields)) d.append(el("dt", {}, words(k)), el("dd", {}, siteValue(k, f), el("small", { class: "note", style: "display:block" }, [f.source, f.as_of].filter(Boolean).join(", "))));
  out.replaceChildren(el("h2", { style: "margin-top:1.4rem" }, r.location.place?.name || at.map((x) => x.toFixed(5)).join(", ")), d,
    el("p", { class: "note" }, "“None mapped” doesn’t prove nothing is there. Elevation includes buildings and trees. This is not a flood, legal or engineering assessment."));
  L.marker(at, { icon: pin(1) }).addTo(layer);
  if (!map.getBounds().contains(at)) map.setView(at, 15);
}
async function run(body) {
  const mine = ++ticket, m = mode;
  out.replaceChildren(el("p", { class: "note" }, m === "site" ? "Looking up the site…" : "Searching…"));
  try {
    const r = await api("/demo/" + m, body);
    if (mine !== ticket) return;
    layer.clearLayers();
    ({ search: drawSearch, site: drawSite }[m] || drawRecord)(r);
    raw.hidden = false; $("pre", raw).textContent = JSON.stringify(r, null, 2);
  } catch (e) { if (mine === ticket) { out.replaceChildren(el("p", { class: "err" }, e.message)); raw.hidden = true; } }
}
$("#p-search").addEventListener("submit", (e) => {
  e.preventDefault();
  const body = { query: $("#q").value.trim(), limit: 12 };
  if (!body.query) return;
  if ($("#here").checked) { const b = map.getBounds(); body.bbox = [b.getSouth(), b.getWest(), b.getNorth(), b.getEast()]; }
  history.replaceState(null, "", "?q=" + encodeURIComponent(body.query));
  run(body);
});
$("#p-record").addEventListener("submit", (e) => {
  e.preventDefault();
  const body = { name: $("#name").value };
  for (const k of ["address", "phone"]) if ($("#" + k).value.trim()) body[k] = $("#" + k).value;
  if (mode === "validate" && $("#verify").checked) body.verify = true;
  run(body);
});
$("#p-site").addEventListener("submit", (e) => {
  e.preventDefault();
  const s = $("#spot").value.trim(), m = s.match(/^(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)$/);
  run(m ? { lat: +m[1], lng: +m[2] } : { place: s });
});
map.on("click", (e) => {
  if (mode !== "site") return;
  const p = e.latlng.wrap(), lat = +p.lat.toFixed(6), lng = +p.lng.toFixed(6);
  $("#spot").value = `${lat}, ${lng}`; run({ lat, lng });
});
const tabs = [...document.querySelectorAll("[role=tab]")];
function select(t, focus) {
  mode = t.id.slice(2); ticket++;
  tabs.forEach((x) => { x.setAttribute("aria-selected", String(x === t)); x.tabIndex = x === t ? 0 : -1; });
  $("#p-search").hidden = mode !== "search"; $("#p-record").hidden = mode === "search" || mode === "site"; $("#p-site").hidden = mode !== "site";
  if (!$("#p-record").hidden) { $("#p-record").setAttribute("aria-labelledby", t.id); $("#go").textContent = mode === "validate" ? "Validate" : "Enrich"; $("#vwrap").hidden = mode !== "validate"; }
  out.replaceChildren(); raw.hidden = true; layer.clearLayers();
  if (focus) t.focus();
}
tabs.forEach((t, i) => { t.addEventListener("click", () => select(t)); t.addEventListener("keydown", (e) => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) select(tabs[(i + d + tabs.length) % tabs.length], true); }); });
const q = new URLSearchParams(location.search).get("q");
if (q) { $("#q").value = q.slice(0, 300); $("#p-search").requestSubmit(); }
