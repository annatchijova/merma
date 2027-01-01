"use strict";
const $ = (s) => document.querySelector(s);
$("#login").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: new FormData(ev.target).get("email") }) });
  $("#msg").textContent = (await r.json()).msg;
});
$("#exportar").addEventListener("click", async () => {
  const r = await fetch("/api/export/me");
  if (!r.ok) return ($("#msg").textContent = "Entrá con tu link primero.");
  const url = URL.createObjectURL(new Blob([await r.text()], { type: "application/json" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: "mi-registro.json" });
  a.click(); URL.revokeObjectURL(url);
});
(async () => {
  const g = await fetch("/api/registro"); if (g.ok) $("#registro").textContent = JSON.stringify(await g.json(), null, 1);
  const v = await fetch("/api/trips"); if (v.ok) $("#viajes").textContent = JSON.stringify(await v.json(), null, 1);
  const i = await fetch("/api/expediente"); if (i.ok) $("#indice").textContent = JSON.stringify(await i.json(), null, 1);
})();
