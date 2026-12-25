"use strict";
(async () => {
  const box = $("#packs");
  try {
    const { enabled, packs } = await api("/v1/billing/packs");
    const t = el("table", {}, el("tr", {}, el("th", {}, "Pack"), el("th", {}, "Credits"), el("th", {}, "Price"), el("th", {}, "Per 1,000")));
    for (const p of packs) t.append(el("tr", {}, el("td", {}, p.id[0].toUpperCase() + p.id.slice(1)), el("td", {}, p.credits.toLocaleString("en-US")), el("td", {}, "$" + p.price_usd), el("td", {}, "$" + p.usd_per_1000.toFixed(2))));
    box.replaceChildren(el("div", { class: "scroll" }, t),
      enabled ? el("p", { style: "margin-top:1.2rem" }, el("a", { class: "btn", href: "/dashboard" }, "Buy from your dashboard"))
              : el("p", { class: "note", style: "margin-top:1rem" }, "Packs aren’t on sale yet. Prices are in US dollars, before tax, and may change before launch."));
  } catch (x) { box.replaceChildren(el("p", { class: "err" }, x.message)); }
})();
