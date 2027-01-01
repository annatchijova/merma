"""
Registro propio de lo que la medida cambia: la medida, eventos perdidos y gastos.

Regla de origen: TODO lo de este módulo lo carga la dueña, a mano, uno por
uno. No hay ningún camino de código que genere eventos perdidos o gastos
automáticamente (ni por calendario, ni por estimación, ni por repetición).
Un registro inflado se cae entero; uno sobrio se sostiene.

Esa frase obliga también a los valores por defecto. Por eso la atribución
arranca en `indeterminado` y nunca se completa sola: el camino cómodo —cargar
cuarenta eventos de corrido— no puede ser el que atribuye todo a la medida.

- measure.configured: la medida como radio en metros (por defecto 500) y, si
  ella lo carga, el centro, con su ventana de vigencia. El código no trae
  datos reales de ninguna zona. Cambiar la medida es un evento nuevo; las
  anteriores quedan.
- missed.recorded: algo que tenía pensado hacer y no hizo: qué era, cuándo,
  dónde, a qué lo atribuye, con qué confianza, cómo sabe la fecha, quién
  puede confirmarlo, y pruebas por hash.
- expense.recorded: monto (texto decimal, nunca float), moneda, quién pagó,
  concepto, fecha, comprobante opcional por hash y vínculo opcional a un
  viaje o evento perdido.
- period.closed: parte negativo. "En este período no hubo nada que
  registrar", firmado y fechado. Sin esto, un día sin entradas es
  indistinguible de un día no cargado, y la serie queda expuesta a "registró
  los días que le convenían".
- backfill.opened / backfill.closed: envuelven una carga retrospectiva. Un
  racimo de entradas selladas en la misma hora es, visto de afuera, la forma
  de una fabricación; declararlo lo convierte en un acto acotado.
- record.corrected / record.retracted: corrección o retiro con motivo,
  apuntando al evento. Nunca se pisa.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from . import geo
from .canonical import format_ts, parse_ts
from .store import Store

DEFAULT_RADIUS_M = 500
AMOUNT = re.compile(r"^\d{1,12}(\.\d{1,2})?$")
CURRENCY = re.compile(r"^[A-Z]{3}$")

# Vocabulario cerrado. Un resumen estadístico sobre categorías libres no es
# verificable por un tercero: sería la dueña afirmando algo sobre sus propios
# datos. El verificador independiente valida estos mismos conjuntos.
ATTRIBUTIONS = ("transporte", "miedo", "salud", "dinero", "otro", "indeterminado")
CONFIDENCE = ("documentada", "estimada")
DATE_SOURCES = ("comprobante", "mensaje", "agenda", "memoria")

MISSED_FIELDS = ("what", "planned_at", "place", "why_not", "attribution", "confidence",
                 "date_source", "witness", "evidence")
EXPENSE_FIELDS = ("amount", "currency", "paid_by", "concept", "spent_at", "date_source",
                  "receipt_sha256", "related_to")


def _text(v: Any, field: str, n: int, required: bool = True) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise ValueError(f"Falta {field}.")
        return None
    if not isinstance(v, str):
        raise ValueError(f"{field} tiene que ser texto.")
    if len(v.strip()) > n:
        raise ValueError(f"{field} supera {n} caracteres.")
    return v.strip()


def _enum(v: Any, allowed: tuple[str, ...], field: str, default: str | None = None) -> str:
    if v is None and default is not None:
        return default
    if v not in allowed:
        raise ValueError(f"{field} tiene que ser uno de: {', '.join(allowed)}.")
    return v


def _time(v: Any, field: str) -> dict[str, str]:
    return {"utc": format_ts(parse_ts(v, field)), "original": v}


def _attached(store: Store) -> set[str]:
    return {e.payload["sha256"] for e in store.entries(("blob.attached",))}


def _evidence(store: Store, hashes: Any) -> list[str]:
    hashes = hashes or []
    if not isinstance(hashes, list):
        raise ValueError("evidence es una lista de hashes.")
    att = _attached(store)
    for h in hashes:
        if h not in att:
            raise ValueError("Cada prueba tiene que adjuntarse antes (blob.attached).")
    return sorted(set(hashes))


# ---------- medida ----------

def configure_measure(store: Store, owner: str, *, radius_m: int = DEFAULT_RADIUS_M,
                      center: dict[str, str] | None = None, label: str | None = None,
                      ordered_on: str | None = None, valid_from: str | None = None,
                      valid_until: str | None = None):
    """La medida, con su ventana de vigencia.

    Sin ventana, un hecho podría quedar atribuido a una medida que ese día no
    regía, y eso lo encuentra cualquiera que compare fechas con la resolución.
    """
    if not isinstance(radius_m, int) or isinstance(radius_m, bool) or radius_m <= 0:
        raise ValueError("El radio es un entero de metros mayor que 0.")
    vf = _time(valid_from, "valid_from") if valid_from else None
    vu = _time(valid_until, "valid_until") if valid_until else None
    if vf and vu and vu["utc"] <= vf["utc"]:
        raise ValueError("valid_until tiene que ser posterior a valid_from.")
    return store.append("measure.configured", owner, {
        "kind": "radio", "radius_m": radius_m,
        "center": geo.point(center, "center") if center else None,
        "label": _text(label, "label", 200, required=False),
        "ordered_on": _time(ordered_on, "ordered_on") if ordered_on else None,
        "valid_from": vf, "valid_until": vu,
    })


def current_measure(store: Store) -> dict[str, Any] | None:
    last = None
    for e in store.entries(("measure.configured",)):
        last = {**e.payload, "seq": e.seq, "entry_hash": e.entry_hash}
    return last


def _measure_covers(measure: dict[str, Any] | None, when: dict[str, str]) -> bool | None:
    """¿La medida regía en esa fecha? None si no se declaró la ventana."""
    if measure is None:
        return None
    vf, vu = measure.get("valid_from"), measure.get("valid_until")
    if not vf and not vu:
        return None
    if vf and when["utc"] < vf["utc"]:
        return False
    if vu and when["utc"] > vu["utc"]:
        return False
    return True


# ---------- eventos perdidos ----------

def _missed_payload(store: Store, d: dict[str, Any], partial: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "what" in d or not partial:
        out["what"] = _text(d.get("what"), "qué era", 500)
    if "planned_at" in d or not partial:
        out["planned_at"] = _time(d.get("planned_at"), "planned_at")
    if "place" in d or not partial:
        out["place"] = geo.declared_location(d.get("place"))
    if "why_not" in d or not partial:
        out["why_not"] = _text(d.get("why_not"), "por qué no fue", 1000)
    if "attribution" in d or not partial:
        # Por defecto 'indeterminado', nunca inferido. El sistema no completa
        # una atribución que la dueña no eligió.
        out["attribution"] = _enum(d.get("attribution"), ATTRIBUTIONS,
                                   "attribution", default="indeterminado")
    if "confidence" in d or not partial:
        out["confidence"] = _enum(d.get("confidence"), CONFIDENCE,
                                  "confidence", default="estimada")
    if "date_source" in d or not partial:
        out["date_source"] = _enum(d.get("date_source"), DATE_SOURCES,
                                   "date_source", default="memoria")
    if "witness" in d or not partial:
        # Un no-evento no deja rastro propio, pero deja testigo.
        out["witness"] = _text(d.get("witness"), "testigo", 200, required=False)
    if "evidence" in d or not partial:
        out["evidence"] = _evidence(store, d.get("evidence"))
    return out


def _measure_link(store: Store, attribution: str, planned: dict[str, str]) -> dict[str, Any]:
    """El vínculo con la medida es derivado de la atribución, no una casilla
    aparte que se pueda dejar marcada sin pensar."""
    if attribution != "transporte":
        return {"measure_hash": None, "measure_in_force": None}
    m = current_measure(store)
    if m is None:
        raise ValueError("Configurá la medida antes de atribuir un evento al transporte.")
    return {"measure_hash": m["entry_hash"], "measure_in_force": _measure_covers(m, planned)}


def record_missed(store: Store, owner: str, data: dict[str, Any], *,
                  client_event_id: str | None = None):
    p = _missed_payload(store, data, partial=False)
    p.update(_measure_link(store, p["attribution"], p["planned_at"]))
    p["client_event_id"] = client_event_id
    return store.append("missed.recorded", owner, p, client_event_id=client_event_id)


# ---------- gastos ----------

def _expense_payload(store: Store, d: dict[str, Any], partial: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "amount" in d or not partial:
        a = d.get("amount")
        if not isinstance(a, str) or not AMOUNT.match(a):
            raise ValueError("Monto como texto con punto decimal, ej. \"12500.50\".")
        out["amount"] = a
    if "currency" in d or not partial:
        c = d.get("currency", "ARS")
        if not isinstance(c, str) or not CURRENCY.match(c):
            raise ValueError("Moneda en código de 3 letras (ARS, USD...).")
        out["currency"] = c
    if "paid_by" in d or not partial:
        out["paid_by"] = _text(d.get("paid_by"), "quién pagó", 120)
    if "concept" in d or not partial:
        out["concept"] = _text(d.get("concept"), "concepto", 500)
    if "spent_at" in d or not partial:
        out["spent_at"] = _time(d.get("spent_at"), "spent_at")
    if "date_source" in d or not partial:
        out["date_source"] = _enum(d.get("date_source"), DATE_SOURCES,
                                   "date_source", default="memoria")
    if "receipt_sha256" in d or not partial:
        r = d.get("receipt_sha256")
        if r is not None and r not in _attached(store):
            raise ValueError("El comprobante tiene que adjuntarse antes (blob.attached).")
        out["receipt_sha256"] = r
    if "related_to" in d or not partial:
        rel = d.get("related_to")
        if rel is not None:
            e = store.by_hash(rel)
            if e is None or e.event_type not in ("trip.recorded", "missed.recorded"):
                raise ValueError("related_to apunta a un viaje o a un evento perdido.")
        out["related_to"] = rel
    return out


def record_expense(store: Store, owner: str, data: dict[str, Any], *,
                   client_event_id: str | None = None):
    p = _expense_payload(store, data, partial=False)
    p["client_event_id"] = client_event_id
    return store.append("expense.recorded", owner, p, client_event_id=client_event_id)


# ---------- fechas declaradas ----------

DATED = {"trip.recorded": "declared_at", "missed.recorded": "planned_at",
         "expense.recorded": "spent_at"}


def _declared_dates(store: Store) -> list[tuple[int, str]]:
    """(seq, fecha declarada vigente) de cada hecho no retirado."""
    out: dict[str, tuple[int, str]] = {}
    for e in store.entries((*DATED, "trip.corrected", "trip.retracted",
                            "record.corrected", "record.retracted")):
        if e.event_type in DATED:
            out[e.entry_hash] = (e.seq, e.payload[DATED[e.event_type]]["utc"])
            continue
        target = e.payload.get("trip_id") or e.payload.get("target")
        if e.event_type.endswith(".retracted"):
            out.pop(target, None)
        elif target in out:
            for f in DATED.values():
                if f in e.payload["changes"]:
                    out[target] = (out[target][0], e.payload["changes"][f]["utc"])
    return list(out.values())


def _past_period(store: Store, period_from: str, period_to: str):
    pf, pt = _time(period_from, "period_from"), _time(period_to, "period_to")
    if pt["utc"] <= pf["utc"]:
        raise ValueError("period_to tiene que ser posterior a period_from.")
    if pt["utc"] > store.clock():
        raise ValueError("El período todavía no terminó: no se puede afirmar nada "
                         "sobre días que no pasaron.")
    return pf, pt


# ---------- parte negativo ----------

def close_period(store: Store, owner: str, *, period_from: str, period_to: str,
                 note: str | None = None):
    """Afirma que en ese período no hubo nada que registrar.

    Convierte el silencio en una afirmación positiva y fechada: sin esto, un
    día sin entradas es indistinguible de un día no cargado. Se niega si ya
    hay hechos vigentes adentro: la cadena se contradiría a sí misma.
    """
    pf, pt = _past_period(store, period_from, period_to)
    inside = sum(1 for _, when in _declared_dates(store) if pf["utc"] <= when <= pt["utc"])
    if inside:
        raise ValueError(f"Hay {inside} hechos registrados en ese período; no se puede "
                         "afirmar que no hubo nada.")
    return store.append("period.closed", owner, {
        "period_from": pf, "period_to": pt,
        "note": _text(note, "nota", 500, required=False)})


# ---------- carga retrospectiva ----------

def open_backfill(store: Store, owner: str, *, period_from: str, period_to: str,
                  sources: list[str], reason: str):
    """Abre un bloque de carga de hechos pasados, declarándolo como tal."""
    if not isinstance(sources, list) or not sources:
        raise ValueError("Declará con qué fuentes se reconstruye el período.")
    bad = [s for s in sources if s not in DATE_SOURCES]
    if bad:
        raise ValueError(f"Fuentes desconocidas: {sorted(set(bad))}.")
    if _open_backfill(store) is not None:
        raise ValueError("Ya hay una carga retrospectiva abierta.")
    pf, pt = _past_period(store, period_from, period_to)
    return store.append("backfill.opened", owner, {
        "period_from": pf, "period_to": pt, "sources": sorted(set(sources)),
        "reason": _text(reason, "motivo", 500)})


def _open_backfill(store: Store):
    current = None
    for e in store.entries(("backfill.opened", "backfill.closed")):
        current = e if e.event_type == "backfill.opened" else None
    return current


def close_backfill(store: Store, owner: str):
    """Cierra el bloque contando lo cargado. Lo que entró durante la carga pero
    con fecha fuera del período declarado se cuenta aparte, no se mezcla."""
    opened = _open_backfill(store)
    if opened is None:
        raise ValueError("No hay ninguna carga retrospectiva abierta.")
    pf, pt = opened.payload["period_from"]["utc"], opened.payload["period_to"]["utc"]
    block = [when for seq, when in _declared_dates(store) if seq > opened.seq]
    inside = sum(1 for when in block if pf <= when <= pt)
    return store.append("backfill.closed", owner, {
        "opened": opened.entry_hash, "entries": inside,
        "outside_period": len(block) - inside})


# ---------- corrección y retiro ----------

def _target(store: Store, target_hash: str):
    e = store.by_hash(target_hash)
    if e is None or e.event_type not in ("missed.recorded", "expense.recorded"):
        raise ValueError("Sólo se corrige o retira un evento perdido o un gasto registrado.")
    return e


def correct_record(store: Store, owner: str, target_hash: str, changes: dict[str, Any],
                   reason: str):
    e = _target(store, target_hash)
    allowed = MISSED_FIELDS if e.event_type == "missed.recorded" else EXPENSE_FIELDS
    bad = set(changes) - set(allowed)
    if bad or not changes:
        raise ValueError(f"Cambios inválidos: {sorted(bad) or 'ninguno'}.")
    fn = _missed_payload if e.event_type == "missed.recorded" else _expense_payload
    clean = fn(store, changes, partial=True)
    if "attribution" in clean or "planned_at" in clean:
        # Cambiar la atribución o la fecha cambia el vínculo derivado.
        now = {**e.payload}
        for c in store.entries(("record.corrected",)):
            if c.payload["target"] == target_hash:
                now.update(c.payload["changes"])
        now.update(clean)
        clean.update(_measure_link(store, now["attribution"], now["planned_at"]))
    return store.append("record.corrected", owner, {
        "target": target_hash, "target_type": e.event_type,
        "changes": clean,
        "reason": _text(reason, "motivo", 500)})


def retract_record(store: Store, owner: str, target_hash: str, reason: str):
    e = _target(store, target_hash)
    return store.append("record.retracted", owner, {
        "target": target_hash, "target_type": e.event_type,
        "reason": _text(reason, "motivo", 500)})


# ---------- vistas ----------

def _retrospective_days(planned: dict[str, str], received: str) -> int:
    return max(0, (parse_ts(received, "received_at") - parse_ts(planned["utc"], "utc")).days)


def _periods_closed(store: Store) -> list[dict[str, Any]]:
    """Partes negativos, cada uno con cuántos hechos aparecieron después adentro.

    Recordar algo más tarde es legítimo; que el parte siga diciendo "nada" sin
    que se note, no.
    """
    dates = _declared_dates(store)
    return [{**e.payload, "seq": e.seq,
             "contradicted_by": sum(1 for _, when in dates
                                    if e.payload["period_from"]["utc"] <= when
                                    <= e.payload["period_to"]["utc"])}
            for e in store.entries(("period.closed",))]


def current_records(store: Store) -> dict[str, Any]:
    items: dict[str, dict[str, Any]] = {}
    for e in store.entries(("missed.recorded", "expense.recorded", "record.corrected",
                            "record.retracted")):
        if e.event_type in ("missed.recorded", "expense.recorded"):
            items[e.entry_hash] = {
                "id": e.entry_hash, "type": e.event_type, "seq": e.seq,
                "received_at": e.received_at,
                "current": dict(e.payload), "retracted": None,
                "history": [{"seq": e.seq, "event": e.event_type}]}
        else:
            it = items[e.payload["target"]]
            it["history"].append({"seq": e.seq, "event": e.event_type,
                                  "reason": e.payload["reason"]})
            if e.event_type == "record.corrected":
                it["current"].update(e.payload["changes"])
            else:
                it["retracted"] = e.payload["reason"]
    for it in items.values():
        # Derivado, nunca declarado: cuántos días pasaron entre el hecho y su
        # registro, según la fecha vigente. La cadena prueba cuándo se
        # registró, no cuándo ocurrió; esto deja la distancia a la vista.
        when = it["current"].get("planned_at") or it["current"].get("spent_at")
        it["retrospective_days"] = _retrospective_days(when, it["received_at"])
    missed = [i for i in items.values() if i["type"] == "missed.recorded"]
    expenses = [i for i in items.values() if i["type"] == "expense.recorded"]
    totals: dict[str, Decimal] = {}
    for x in expenses:
        if not x["retracted"]:
            c = x["current"]
            totals[c["currency"]] = totals.get(c["currency"], Decimal(0)) + Decimal(c["amount"])

    # El resumen que el informe puede sostener: cuenta por atribución en vez
    # de afirmar que la medida causó todo.
    by_attribution = {a: 0 for a in ATTRIBUTIONS}
    by_confidence = {c: 0 for c in CONFIDENCE}
    for x in missed:
        if x["retracted"]:
            continue
        by_attribution[x["current"].get("attribution", "indeterminado")] += 1
        by_confidence[x["current"].get("confidence", "estimada")] += 1

    opened = _open_backfill(store)
    return {"measure": current_measure(store), "missed": missed, "expenses": expenses,
            "expense_totals": {k: f"{v:.2f}" for k, v in sorted(totals.items())},
            "periods_closed": _periods_closed(store),
            "backfill_open": ({"seq": opened.seq, **opened.payload} if opened else None),
            "missed_by_attribution": by_attribution,
            "missed_by_confidence": by_confidence,
            "origin_note": "Cada evento perdido y cada gasto lo cargó la dueña a mano; "
                           "el sistema no genera ninguno. La atribución por defecto es "
                           "'indeterminado' y nunca se infiere.",
            "reading_note": "Los eventos no atribuidos a 'transporte' no se cuentan como "
                            "efecto de la medida. Un período sin entradas sólo está "
                            "cubierto si existe un parte negativo (period.closed)."}
