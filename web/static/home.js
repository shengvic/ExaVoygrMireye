"use strict";
const wide = matchMedia("(min-width:821px)").matches;
const map = makeMap("heromap", { zoomControl: false, dragging: false, scrollWheelZoom: false, doubleClickZoom: false, touchZoom: false, boxZoom: false, keyboard: false, tap: false });
map.setView(wide ? [10.7755, 106.668] : [10.758, 106.698], 14);
const show = (id, path, body, pick) => api("/demo/" + path, body).then((r) => { $(id).textContent = `POST /v1/${path}\n${JSON.stringify(body)}\n\n${JSON.stringify(pick(r), null, 2)}`; return r; })
  .catch((e) => { $(id).textContent = e.message; });
api("/demo/search", { query: "cà phê quận 1", limit: 10 }).then((r) => r.results.forEach((p, i) =>
  L.marker([p.location.lat, p.location.lng], { icon: pin(i + 1), keyboard: false, interactive: false }).addTo(map))).catch(() => {});
show("#ex-search", "search", { query: "cà phê gần chợ Bến Thành", limit: 5 }, (r) => {
  const p = r.results[0];
  return { results: p && [{ name: p.name, category: p.category, address: p.address, distance_m: p.distance_m, existence_confidence: p.existence_confidence }, "…"], interpreted: { categories: r.interpreted.categories, near: r.interpreted.near } };
});
const rec = { name: "Continental Saigon Hotel", address: "Cong truong Lam Son, Quan 1" };
show("#ex-validate", "validate", rec, ({ status, match, existence_confidence, reasons, as_of }) => ({ status, match, existence_confidence, reasons, as_of }));
show("#ex-enrich", "enrich", { ...rec, attributes: ["phone", "website", "email"] }, ({ matched, attributes, missing }) => ({ matched, attributes, missing }));
show("#ex-site", "site", { place: "chợ Bến Thành", groups: ["terrain", "water"] }, ({ fields: f }) => ({ fields: { elevation: f.elevation, nearest_waterway: f.nearest_waterway } }));
api("/v1/stats").then((s) => {
  const f = (n) => (n || 0).toLocaleString("en-US");
  for (const [k, v] of [["places in Vietnam", s.places], ["records added", s.changes.added], ["records removed", s.changes.removed], ["renamed", s.changes.renamed], ["moved over 50 m", s.changes.moved], ["contact details changed", s.changes.contact_changed]])
    $("#figs").append(el("div", {}, el("dt", {}, k), el("dd", {}, f(v))));
  $("#figs").after(el("p", { class: "note", style: "margin-top:1.2rem" }, `Release ${s.release} compared with ${s.previous_release}.`));
}).catch(() => {});
const cfg = (key) => JSON.stringify({ mcpServers: { toado: { type: "http", url: location.origin + "/mcp", headers: { "x-api-key": key } } } }, null, 2);
$("#mcpcfg").textContent = cfg("YOUR_KEY");
$("#keyform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const b = $("button", e.target); b.disabled = true;
  try {
    const key = await newKey("website");
    $("#keyout").replaceChildren(el("p", { style: "margin-top:1rem" }, "Your key. Copy it now, it won’t be shown again:"), el("pre", { tabindex: "0" }, key));
    e.target.hidden = true;
  } catch (x) { $("#keyout").replaceChildren(el("p", { class: "err" }, x.message)); b.disabled = false; }
});
