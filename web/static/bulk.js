"use strict";
const box = $("#jobout"), say = (...n) => box.replaceChildren(...n);
$("#mk").addEventListener("click", async (e) => {
  e.target.disabled = true;
  try { const k = await newKey("bulk page"); $("#key").value = k; say(el("p", {}, "Your new key. Copy it now, it won’t be shown again:"), el("pre", { tabindex: "0" }, k)); }
  catch (x) { say(el("p", { class: "err" }, x.message)); e.target.disabled = false; }
});
$("#bulk").addEventListener("submit", async (e) => {
  e.preventDefault();
  const h = { "x-api-key": $("#key").value.trim() }, go = $("button:not([type])", e.target), file = $("#file").files[0];
  if (file.size > 5e6) return say(el("p", { class: "err" }, "This file is over 5 MB. Split it and upload the parts."));
  go.disabled = true; say(el("p", {}, "Uploading…"));
  try {
    let j = await api("/v1/jobs?kind=" + $("#kind").value, await file.text(), { ...h, "content-type": "text/csv" });
    const bar = el("progress", { max: j.total, value: 0 }), txt = el("p", {});
    say(txt, bar);
    while (j.status !== "completed" && j.status !== "failed") {
      txt.textContent = `${j.done.toLocaleString("en-US")} of ${j.total.toLocaleString("en-US")} rows done. Job ${j.id}`; bar.value = j.done;
      await new Promise((r) => setTimeout(r, 1000)); j = await api("/v1/jobs/" + j.id, undefined, h);
    }
    const res = await fetch(`/v1/jobs/${j.id}/results?format=csv`, { headers: h });
    if (!res.ok) throw new Error("The job finished but the results couldn’t be downloaded. Try again.");
    const url = URL.createObjectURL(await res.blob());
    say(el("p", {}, `Done. ${j.total.toLocaleString("en-US")} rows, ${j.credits.toLocaleString("en-US")} credits used.`), el("a", { class: "btn", href: url, download: j.id + ".csv" }, "Download results"));
  } catch (x) { say(el("p", { class: "err" }, x.message)); }
  go.disabled = false;
});
