// Cola offline: cada carga se guarda primero en el dispositivo con su hora de
// captura y un id propio. Se envía cuando hay señal. Los viajes son
// idempotentes por client_event_id. El desfase entre captura y recepción
// queda en el registro, no se esconde.
"use strict";
const COLA = "merma.cola.v2", CLAVE = "merma.clave";
const $ = (s) => document.querySelector(s);
const cola = () => JSON.parse(localStorage.getItem(COLA) || "[]");
const guardarCola = (c) => { localStorage.setItem(COLA, JSON.stringify(c)); $("#cola").textContent = c.length; };
const clave = () => localStorage.getItem(CLAVE) || "";
const auth = () => ({ Authorization: "Bearer " + clave() });

function isoConZona(d) {
  const off = -d.getTimezoneOffset(), s = off >= 0 ? "+" : "-", a = Math.abs(off);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}${s}${p(a / 60 | 0)}:${p(a % 60)}`;
}

function rolDe(file, porDefecto) {
  if (file.type.startsWith("audio/")) return "grabacion_audio";
  if (file.type.startsWith("video/")) return "grabacion_video";
  return porDefecto;
}

async function subir(file, rol) {
  const r = await fetch("/api/blobs", { method: "POST", body: file,
    headers: { ...auth(), "Content-Type": file.type || "application/octet-stream", "X-Filename": file.name, "X-Role": rol } });
  if (!r.ok) throw new Error(await r.text());
  return (await r.json()).sha256;
}

function ubicacionCruda() {
  return new Promise((ok) => {
    if (!navigator.geolocation) return ok(null);
    navigator.geolocation.getCurrentPosition(
      (p) => ok({ source: "navegador", lat: p.coords.latitude.toFixed(6), lon: p.coords.longitude.toFixed(6), accuracy_m: Math.round(p.coords.accuracy) }),
      () => ok(null), { enableHighAccuracy: true, timeout: 10000 });
  });
}

async function vaciarCola() {
  let c = cola();
  for (const item of [...c]) {
    try {
      const r = await fetch(item.url, { method: "POST", headers: { ...auth(), "Content-Type": "application/json" }, body: JSON.stringify(item.body) });
      if (r.status === 201 || r.status === 200) { c = c.filter((x) => x.id !== item.id); guardarCola(c); }
      else if (r.status === 400) { $("#estado").textContent = "Rechazado (queda en cola para revisar): " + (await r.text()); break; }
      else break;
    } catch { break; } // sin señal: queda en cola
  }
  $("#estado").textContent = navigator.onLine ? "Con señal" : "Sin señal: se guarda en el dispositivo";
  listar();
}

async function listar() {
  try {
    const r = await fetch("/api/trips", { headers: auth() });
    if (!r.ok) return;
    const ol = $("#lista"); ol.replaceChildren();
    for (const t of (await r.json()).reverse()) {
      const li = document.createElement("li"), c = t.current;
      const notas = [...t.time_notes, ...(t.location_notes || [])];
      li.textContent = `${c.declared_at.original} · ${c.mode} ${c.line || ""} ${c.internal_number ? "int. " + c.internal_number : ""} → ${c.destination}` +
        (t.retracted ? " [retirado]" : "") + (notas.length ? " · " + notas.join(" ") : "");
      ol.append(li);
    }
  } catch {}
}

function encolar(url, body) {
  guardarCola([...cola(), { id: crypto.randomUUID(), url, body }]);
  vaciarCola();
}

$("#viaje").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target), id = crypto.randomUUID();
  const body = {
    client_event_id: id, device_captured_at: isoConZona(new Date()),
    declared_at: isoConZona(new Date(f.get("declared_at"))),
    mode: f.get("mode"), line: f.get("line") || null,
    internal_number: f.get("internal_number") || null, destination: f.get("destination"),
    declared_location: f.get("place") ? { label: f.get("place") } : null,
    device_location_raw: f.get("geo") ? await ubicacionCruda() : null,
    photo_sha256: null,
  };
  const file = f.get("file");
  if (file && file.size) {
    try { body.photo_sha256 = await subir(file, rolDe(file, "foto_viaje")); }
    catch (e) { $("#estado").textContent = "El archivo no se pudo subir; el viaje se guarda sin él. " + e.message; }
  }
  ev.target.reset();
  encolar("/api/trips", body);
});

$("#perdido").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  encolar("/api/missed", {
    what: f.get("what"), planned_at: isoConZona(new Date(f.get("planned_at"))),
    place: f.get("place") ? { label: f.get("place") } : null,
    why_not: f.get("why_not"), attribution: f.get("attribution"),
    confidence: f.get("confidence"), date_source: f.get("date_source"),
    witness: f.get("witness") || null, evidence: [],
  });
  ev.target.reset();
});

$("#gasto").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const body = { amount: f.get("amount"), currency: f.get("currency").toUpperCase(), paid_by: f.get("paid_by"),
    concept: f.get("concept"), spent_at: isoConZona(new Date(f.get("spent_at"))), receipt_sha256: null, related_to: null };
  const file = f.get("file");
  if (file && file.size) {
    try { body.receipt_sha256 = await subir(file, "comprobante"); }
    catch (e) { $("#estado").textContent = "El comprobante no se pudo subir; el gasto se guarda sin él. " + e.message; }
  }
  ev.target.reset();
  encolar("/api/expenses", body);
});

$("#guardar").addEventListener("click", () => { localStorage.setItem(CLAVE, $("#clave").value); $("#clave").value = ""; vaciarCola(); });
window.addEventListener("online", vaciarCola);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
guardarCola(cola()); vaciarCola();
