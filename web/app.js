// Cola offline: cada carga se guarda primero en el dispositivo con su hora de
// captura y un id propio. Se envía cuando hay señal. Todo es idempotente por
// client_event_id: si la respuesta se pierde, reenviar no duplica. El desfase
// entre captura y recepción queda en el registro, no se esconde.
"use strict";
const COLA = "merma.cola.v2", RECHAZADOS = "merma.rechazados.v1", CLAVE = "merma.clave";
const $ = (s) => document.querySelector(s);
const cola = () => JSON.parse(localStorage.getItem(COLA) || "[]");
const guardarCola = (c) => { localStorage.setItem(COLA, JSON.stringify(c)); $("#cola").textContent = c.length; };
const rechazados = () => JSON.parse(localStorage.getItem(RECHAZADOS) || "[]");
const guardarRechazados = (r) => { localStorage.setItem(RECHAZADOS, JSON.stringify(r)); mostrarRechazados(); };
const estado = (t) => { $("#estado").textContent = t; };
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

function el(tag, texto, ...hijos) {
  const e = document.createElement(tag);
  if (texto) e.textContent = texto;
  e.append(...hijos);
  return e;
}

function boton(texto, fn) {
  const b = el("button", texto);
  b.type = "button";
  b.addEventListener("click", fn);
  return b;
}

const mensajeDe = async (r) => { const t = await r.text(); try { return JSON.parse(t).error || t; } catch { return t; } };

const SIN_CLAVE = "Falta la clave de la dueña, o no es la correcta. Nada se envía hasta guardarla abajo.";

async function subir(file, rol) {
  const r = await fetch("/api/blobs", { method: "POST", body: file,
    headers: { ...auth(), "Content-Type": file.type || "application/octet-stream", "X-Filename": file.name, "X-Role": rol } });
  if (!r.ok) throw new Error(r.status === 401 ? SIN_CLAVE : await mensajeDe(r));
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

let vaciando = false;

async function vaciarCola() {
  if (vaciando) return; // el envío en curso relee la cola y toma lo nuevo
  vaciando = true;
  let aviso = "";
  try {
    for (let item; (item = cola()[0]);) {
      let r;
      try {
        r = await fetch(item.url, { method: "POST", headers: { ...auth(), "Content-Type": "application/json" },
          body: JSON.stringify({ client_event_id: item.id, ...item.body }) });
      } catch { aviso = "Sin señal: queda guardado en el dispositivo."; break; }
      if (r.status === 400) {
        // Se aparta a la vista; no frena lo que viene detrás ni se pierde.
        const error = await mensajeDe(r);
        guardarRechazados([...rechazados().filter((x) => x.id !== item.id), { ...item, error }]);
      } else if (!r.ok) {
        aviso = r.status === 401 ? SIN_CLAVE : `El servidor respondió ${r.status}; queda en cola.`;
        break;
      }
      guardarCola(cola().filter((x) => x.id !== item.id));
    }
  } finally { vaciando = false; }
  const al = await refrescar();
  estado(aviso || al || (rechazados().length ? "Hay cargas que el servidor no aceptó." : "Con señal. Todo enviado."));
}

function mostrarRechazados() {
  const r = rechazados();
  $("#rechazados").hidden = !r.length;
  $("#lista-rechazados").replaceChildren(...r.map((x) => {
    const b = x.body, quitar = () => guardarRechazados(rechazados().filter((y) => y.id !== x.id));
    const reintentar = () => { guardarCola([...cola(), { id: x.id, url: x.url, body: x.body }]); quitar(); vaciarCola(); };
    const descartar = boton("Descartar", () => {
      if (descartar.dataset.seguro) return quitar();
      descartar.dataset.seguro = "1";
      descartar.textContent = "Tocá otra vez para descartar";
    });
    return el("li", `${b.what || b.concept || b.destination} · ${(b.planned_at || b.spent_at || b.declared_at || "").slice(0, 16)} · ${x.error} `,
      boton("Corregir", () => corregir(x)), boton("Reintentar", reintentar), descartar);
  }));
}

// Devuelve lo rechazado a su formulario. Sigue apartado hasta que se reenvía.
function corregir(x) {
  const f = $({ "/api/trips": "#viaje", "/api/missed": "#perdido", "/api/expenses": "#gasto" }[x.url]);
  f.reset();
  for (const [k, v] of Object.entries(x.body)) {
    const c = f.elements[k];
    if (c && typeof v === "string") c.value = c.type === "datetime-local" ? v.slice(0, 16) : v;
  }
  const lugar = x.body.place || x.body.declared_location;
  if (lugar && f.elements.place) f.elements.place.value = lugar.label;
  f.dataset.corrige = x.id;
  f.scrollIntoView();
}

function pintar(sel, filas, vacio) {
  $(sel).replaceChildren(...(filas.length ? filas : [el("li", vacio)]));
}

function fila(x, texto, ruta) {
  const li = el("li", texto);
  if (x.retracted) { li.append(" ", el("em", `Retirado: ${x.retracted.reason || x.retracted}`)); return li; }
  const motivo = el("input");
  motivo.maxLength = 500; motivo.required = true; motivo.setAttribute("aria-label", "Motivo del retiro");
  const form = el("form", "", motivo, el("button", "Retirar"));
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    directo(`${ruta}/${x.id || x.trip_id}/retract`, { reason: motivo.value }, () => "Retirado. La entrada original y el motivo quedan en la cadena.");
  });
  li.append(el("details", "", el("summary", "Retirar (con motivo)"), form));
  return li;
}

const fecha = (t) => (t ? t.original.slice(0, 16).replace("T", " ") : "");
const dia = (t) => (t ? t.original.slice(0, 10) : "");
const distancia = (x) => (x.retrospective_days ? ` · cargado ${x.retrospective_days} ${x.retrospective_days === 1 ? "día" : "días"} después` : "");

// Devuelve un aviso si no pudo leer, o "" si está todo a la vista.
async function refrescar() {
  let t, g;
  try {
    [t, g] = await Promise.all(["/api/trips", "/api/registro"].map((u) => fetch(u, { headers: auth() })));
  } catch { return "Sin señal: lo que cargues se guarda en el dispositivo."; }
  if (t.status === 401) return SIN_CLAVE;
  if (!t.ok || !g.ok) return `El servidor respondió ${t.ok ? g.status : t.status}.`;
  const viajes = await t.json(), reg = await g.json(), m = reg.measure, c = reg.backfill_open;

  pintar("#lista", viajes.reverse().map((x) => {
    const v = x.current, notas = [...x.time_notes, ...(x.location_notes || [])];
    return fila(x, [fecha(v.declared_at), [v.mode, v.line, v.internal_number && "int. " + v.internal_number].filter(Boolean).join(" ") +
      " → " + v.destination, ...notas].join(" · "), "/api/trips");
  }), "Ninguno todavía.");
  pintar("#lista-perdidos", reg.missed.reverse().map((x) => {
    const v = x.current;
    return fila(x, `${fecha(v.planned_at)} · ${v.what} · ${v.attribution}` +
      (v.measure_in_force === false ? " · la medida no regía ese día" : "") + distancia(x), "/api/records");
  }), "Ninguno todavía.");
  pintar("#lista-gastos", reg.expenses.reverse().map((x) => {
    const v = x.current;
    return fila(x, `${fecha(v.spent_at)} · ${v.currency} ${v.amount} · ${v.concept} · pagó ${v.paid_by}` + distancia(x), "/api/records");
  }), "Ninguno todavía.");
  pintar("#lista-periodos", reg.periods_closed.reverse().map((p) => el("li", `${dia(p.period_from)} a ${dia(p.period_to)}` +
    (p.note ? ` · ${p.note}` : "") +
    (p.contradicted_by ? ` · después se registraron ${p.contradicted_by} hechos en esos días` : ""))), "Ninguno todavía.");

  const atrib = Object.entries(reg.missed_by_attribution).filter(([, n]) => n).map(([a, n]) => `${n} ${a}`).join(", ");
  const total = Object.entries(reg.expense_totals).map(([mon, n]) => `${mon} ${n}`).join(", ");
  $("#resumen").textContent = [atrib && "Eventos perdidos: " + atrib, total && "Gastos: " + total].filter(Boolean).join(". ");
  if (m) {
    $("#medida").textContent = `${m.radius_m} m` + (m.label ? ` · ${m.label}` : "") +
      (m.valid_from ? ` · rige desde ${dia(m.valid_from)}` : " · sin fecha de inicio declarada") +
      (m.valid_until ? ` hasta ${dia(m.valid_until)}` : "");
  }
  $("#carga").hidden = !c;
  $("#cerrar-carga").hidden = !c;
  $("#abrir-carga").hidden = !!c;
  if (c) $("#carga").textContent = `Carga de días anteriores abierta: ${dia(c.period_from)} a ${dia(c.period_to)}. Cuando termines, cerrala en «Períodos».`;
  return "";
}

// Lo que afirma algo sobre el conjunto no va a la cola: con algo pendiente
// adentro, la cuenta o el "no hubo nada" saldrían mal.
async function directo(url, body, mensaje) {
  if (cola().length || rechazados().length) {
    estado("Primero tienen que salir de este dispositivo las cargas pendientes y las no aceptadas.");
    return false;
  }
  let r;
  try {
    r = await fetch(url, { method: "POST", headers: { ...auth(), "Content-Type": "application/json" }, body: JSON.stringify(body) });
  } catch { estado("Sin señal: no se registró. Revisá la lista antes de repetirlo."); return false; }
  if (!r.ok) { estado(r.status === 401 ? SIN_CLAVE : await mensajeDe(r)); return false; }
  const texto = mensaje(await r.json());
  await refrescar();
  estado(texto);
  return true;
}

const desdeDia = (d) => (d ? isoConZona(new Date(d + "T00:00:00")) : null);
// Hoy todavía no terminó: el período llega hasta hace un minuto, no hasta las 23:59.
function hastaDia(d) {
  const fin = new Date(d + "T23:59:59"), ahora = new Date(Date.now() - 60000);
  return isoConZona(fin > ahora && fin.toDateString() === ahora.toDateString() ? ahora : fin);
}

// Primero se guarda, después se limpia el formulario: si el dispositivo no
// tiene lugar, lo escrito sigue en pantalla.
function encolar(form, url, body) {
  const viejo = rechazados().find((x) => x.id === form.dataset.corrige);
  if (viejo) {
    for (const k of ["photo_sha256", "receipt_sha256", "device_location_raw"]) if (k in body) body[k] = body[k] || viejo.body[k];
    if (body.evidence && !body.evidence.length) body.evidence = viejo.body.evidence;
  }
  try { guardarCola([...cola(), { id: crypto.randomUUID(), url, body }]); }
  catch { estado("No se pudo guardar en el dispositivo. No cierres la página: el formulario sigue completo."); return; }
  if (viejo) guardarRechazados(rechazados().filter((x) => x.id !== viejo.id));
  delete form.dataset.corrige;
  form.reset();
  vaciarCola();
}

// Si el archivo no sube, avisa y no registra nada; el segundo toque guarda sin él.
async function subirSiHay(form, rol) {
  const file = form.elements.file.files[0];
  if (!file) return null;
  try { return await subir(file, rolDe(file, rol)); }
  catch (e) {
    if (form.dataset.sinArchivo === file.name) { delete form.dataset.sinArchivo; return null; }
    form.dataset.sinArchivo = file.name;
    throw new Error(`El archivo no se pudo subir (${e.message}). Nada se registró: probá de nuevo, o volvé a tocar el botón para guardar sin el archivo.`);
  }
}

// Un toque doble mientras sube el archivo no registra dos veces.
function alEnviar(sel, fn) {
  $(sel).addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const form = ev.target, b = form.querySelector("button");
    if (b.disabled) return;
    b.disabled = true;
    try { await fn(form, new FormData(form)); }
    catch (e) { estado(e.message); }
    finally { b.disabled = false; }
  });
}

alEnviar("#viaje", async (form, f) => {
  const capturado = isoConZona(new Date());
  encolar(form, "/api/trips", {
    device_captured_at: capturado,
    declared_at: isoConZona(new Date(f.get("declared_at"))),
    mode: f.get("mode"), line: f.get("line") || null,
    internal_number: f.get("internal_number") || null, destination: f.get("destination"),
    declared_location: f.get("place") ? { label: f.get("place") } : null,
    photo_sha256: await subirSiHay(form, "foto_viaje"),
    device_location_raw: f.get("geo") ? await ubicacionCruda() : null,
  });
});

alEnviar("#perdido", async (form, f) => {
  const prueba = await subirSiHay(form, "comprobante");
  encolar(form, "/api/missed", {
    what: f.get("what"), planned_at: isoConZona(new Date(f.get("planned_at"))),
    place: f.get("place") ? { label: f.get("place") } : null,
    why_not: f.get("why_not"), attribution: f.get("attribution"),
    confidence: f.get("confidence"), date_source: f.get("date_source"),
    witness: f.get("witness") || null, evidence: prueba ? [prueba] : [],
  });
});

alEnviar("#gasto", async (form, f) => {
  encolar(form, "/api/expenses", {
    amount: f.get("amount"), currency: f.get("currency").toUpperCase(), paid_by: f.get("paid_by"),
    concept: f.get("concept"), spent_at: isoConZona(new Date(f.get("spent_at"))), date_source: f.get("date_source"),
    receipt_sha256: await subirSiHay(form, "comprobante"), related_to: null,
  });
});

alEnviar("#abrir-carga", async (form, f) => {
  if (await directo("/api/backfill/open", { period_from: desdeDia(f.get("from")), period_to: hastaDia(f.get("to")),
    sources: f.getAll("sources"), reason: f.get("reason") }, () => "Carga abierta. Ya podés registrar los días anteriores.")) form.reset();
});

$("#cerrar-carga").addEventListener("click", () => directo("/api/backfill/close", {}, (r) =>
  `Carga cerrada: ${r.entries} hechos en el período` + (r.outside_period ? ` y ${r.outside_period} con fecha fuera de él.` : ".")));

alEnviar("#sin-novedad", async (form, f) => {
  if (await directo("/api/periods", { period_from: desdeDia(f.get("from")), period_to: hastaDia(f.get("to")),
    note: f.get("note") || null }, () => "Período declarado sin novedad.")) form.reset();
});

alEnviar("#form-medida", async (form, f) => {
  if (await directo("/api/measure", { radius_m: Number(f.get("radius_m")), label: f.get("label") || null,
    ordered_on: desdeDia(f.get("ordered_on")), valid_from: desdeDia(f.get("valid_from")),
    valid_until: f.get("valid_until") ? isoConZona(new Date(f.get("valid_until") + "T23:59:59")) : null },
  () => "Medida guardada.")) form.reset();
});

$("#enviar").addEventListener("click", vaciarCola);
$("#guardar").addEventListener("click", () => { localStorage.setItem(CLAVE, $("#clave").value); $("#clave").value = ""; vaciarCola(); });
window.addEventListener("online", vaciarCola);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
guardarCola(cola()); mostrarRechazados(); vaciarCola();
