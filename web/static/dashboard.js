"use strict";
const box = $("#acct"), num = (n) => n.toLocaleString("en-US");
let key = sessionStorage.getItem("toado_key") || "";
async function show() {
  const h = { "x-api-key": key };
  box.replaceChildren(el("p", {}, "Loading…"));
  try {
    const [u, b] = await Promise.all([api("/v1/usage", undefined, h), api("/v1/billing/packs")]);
    sessionStorage.setItem("toado_key", key);
    const d = el("dl", { class: "kv" });
    for (const [k, v] of [["Key ID", u.key_id], ["Free credits left this month", `${num(u.remaining)} of ${num(u.monthly_credits)}`], ["Purchased credits", num(u.purchased_balance)],
      ["Purchased credits used this month", num(u.purchased_used_this_month)], ["Requests this month", num(u.requests)]]) d.append(el("dt", {}, k), el("dd", {}, v));
    const buy = el("div", {}), msg = el("p", { role: "status" });
    if (b.enabled) for (const p of b.packs) buy.append(el("button", { style: "margin:0 .6rem .6rem 0", onclick: async (e) => {
      e.target.disabled = true;
      try { location.href = (await api("/v1/billing/checkout", { pack: p.id }, h)).url; } catch (x) { msg.className = "err"; msg.textContent = x.message; e.target.disabled = false; }
    } }, `${num(p.credits)} credits for $${p.price_usd}`));
    else buy.append(el("p", { class: "note" }, "Credit packs aren’t on sale yet."));
    const orders = el("div", {});
    if (u.purchases.length) {
      const t = el("table", {}, el("tr", {}, el("th", {}, "Date"), el("th", {}, "Pack"), el("th", {}, "Credits"), el("th", {}, "Status")));
      for (const p of u.purchases) t.append(el("tr", {}, el("td", {}, p.at.slice(0, 10)), el("td", {}, p.pack), el("td", {}, num(p.credits)), el("td", {}, p.refunded_at ? "Refunded" : "Paid")));
      orders.append(el("h2", { style: "margin-top:2rem" }, "Purchases"), el("div", { class: "scroll" }, t));
    }
    const out = el("div", { role: "status" });
    const rot = el("button", { class: "ghost", onclick: async () => {
      if (!confirm("Replace this key? The current key stops working at once.")) return;
      try { key = (await api("/v1/keys/rotate", {}, h)).api_key; sessionStorage.setItem("toado_key", key); $("#key").value = key;
        out.replaceChildren(el("p", {}, "Your new key. Copy it now, it won’t be shown again:"), el("pre", { tabindex: "0" }, key)); }
      catch (x) { out.replaceChildren(el("p", { class: "err" }, x.message)); }
    } }, "Replace this key");
    const off = el("button", { class: "ghost", style: "margin-left:.6rem", onclick: () => { sessionStorage.removeItem("toado_key"); key = ""; $("#key").value = ""; box.replaceChildren(); } }, "Sign out");
    box.replaceChildren(d, el("h2", { style: "margin-top:2rem" }, "Buy credits"), buy, msg, orders, el("h2", { style: "margin-top:2rem" }, "Key"), el("p", {}, rot, off), out);
  } catch (x) { box.replaceChildren(el("p", { class: "err" }, x.message)); }
}
$("#signin").addEventListener("submit", (e) => { e.preventDefault(); key = $("#key").value.trim(); show(); });
$("#mk").addEventListener("click", async (e) => {
  e.target.disabled = true;
  try { key = await newKey("dashboard"); $("#key").value = key; await show(); box.prepend(el("p", {}, "Your new key. Copy it now, it won’t be shown again:"), el("pre", { tabindex: "0" }, key)); }
  catch (x) { box.replaceChildren(el("p", { class: "err" }, x.message)); e.target.disabled = false; }
});
if (key) { $("#key").value = key; show(); }
