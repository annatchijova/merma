"""
Bitácora de viajes.

Un viaje tiene TRES tiempos que nunca se colapsan en uno:

    declared_at         la hora que declara la dueña del registro
    device_captured_at  el reloj del dispositivo cuando se cargó
    received_at         el reloj del servidor cuando llegó (va en el sobre)

Si coinciden, bien. Si no, el informe lo DICE (time_report) en vez de elegir
uno. Una carga hecha sin señal y enviada después se ve como tal: el desfase
entre captura y recepción queda a la vista, no escondido.

Correcciones: nunca se pisa un viaje. trip.corrected apunta al hash del
evento que corrige y dice qué cambia y por qué. trip.retracted lo retira
con motivo. La historia completa sigue en la cadena.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

from datetime import timedelta
from typing import Any

from . import geo
from .canonical import format_ts, parse_ts
from .store import Store

MODES = (
    "colectivo", "subte", "premetro", "tren", "lancha", "taxi", "remis",
    "auto_app", "auto_particular", "moto", "bici", "a_pie", "otro",
)
MODES_WITH_LINE = {"colectivo", "subte", "premetro", "tren", "lancha"}

TRIP_FIELDS = ("declared_at", "mode", "line", "internal_number", "destination", "photo_sha256",
               "declared_location")

# Umbrales de aviso. No invalidan nada: sólo hacen visible la diferencia.
GAP_DEVICE_SERVER = timedelta(minutes=5)
GAP_DECLARED_DEVICE = timedelta(minutes=15)


def _clean_str(v: Any, field: str, max_len: int, required: bool) -> str | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise ValueError(f"Falta {field}.")
        return None
    if not isinstance(v, str):
        raise ValueError(f"{field} tiene que ser texto.")
    v = v.strip()
    if len(v) > max_len:
        raise ValueError(f"{field} supera {max_len} caracteres.")
    return v


def _time_pair(value: Any, field: str) -> dict[str, str]:
    """Guarda la hora normalizada a UTC Y el texto original con su offset."""
    dt = parse_ts(value, field)
    return {"utc": format_ts(dt), "original": value}


def line_catalog_check(mode: str, line: str | None) -> dict[str, Any]:
    """
    Enchufe para un catálogo de líneas e internos validado. Por ahora es
    texto libre y se declara así; nunca se afirma una validación que no se hizo.
    """
    return {"checked": False, "source": None,
            "note": "texto libre; catálogo de líneas pendiente de definir"}


def _validate_trip(store: Store, data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "declared_at" in data or not partial:
        out["declared_at"] = _time_pair(data.get("declared_at"), "declared_at")
    if "mode" in data or not partial:
        mode = data.get("mode")
        if mode not in MODES:
            raise ValueError(f"Medio de transporte desconocido: {mode!r}.")
        out["mode"] = mode
    for f, n in (("line", 40), ("internal_number", 20), ("destination", 200)):
        if f in data or not partial:
            out[f] = _clean_str(data.get(f), f, n, required=(f == "destination" and not partial))
    if "photo_sha256" in data or not partial:
        ph = data.get("photo_sha256")
        if ph is not None:
            attached = {e.payload["sha256"] for e in store.entries(("blob.attached",))}
            if ph not in attached:
                raise ValueError("La foto tiene que adjuntarse antes (blob.attached).")
        out["photo_sha256"] = ph
    if "declared_location" in data or not partial:
        out["declared_location"] = geo.declared_location(data.get("declared_location"))
    return out


def record_trip(store: Store, owner: str, data: dict[str, Any], *,
                client_event_id: str | None = None):
    payload = _validate_trip(store, data, partial=False)
    if data.get("device_captured_at"):
        payload["device_captured_at"] = _time_pair(data["device_captured_at"],
                                                   "device_captured_at")
    else:
        payload["device_captured_at"] = None
    # Crudo y no verificado: se guarda, nunca se usa para concluir dónde estuvo.
    payload["device_location_raw"] = geo.device_location(data.get("device_location_raw"))
    payload["line_catalog"] = line_catalog_check(payload["mode"], payload.get("line"))
    payload["client_event_id"] = client_event_id
    return store.append("trip.recorded", owner, payload, client_event_id=client_event_id)


def _trip_root(store: Store, target_hash: str) -> str:
    e = store.by_hash(target_hash)
    if e is None or e.event_type not in ("trip.recorded", "trip.corrected"):
        raise ValueError("Sólo se corrige un viaje registrado o una corrección previa.")
    return e.entry_hash if e.event_type == "trip.recorded" else e.payload["trip_id"]


def correct_trip(store: Store, owner: str, target_hash: str, changes: dict[str, Any],
                 reason: str):
    reason = _clean_str(reason, "motivo", 500, required=True)
    unknown = set(changes) - set(TRIP_FIELDS)
    if unknown:
        raise ValueError(f"Campos que no existen en un viaje: {sorted(unknown)}.")
    if not changes:
        raise ValueError("Una corrección sin cambios no es una corrección.")
    root = _trip_root(store, target_hash)
    return store.append("trip.corrected", owner, {
        "trip_id": root, "corrects": target_hash,
        "changes": _validate_trip(store, changes, partial=True), "reason": reason,
    })


def retract_trip(store: Store, owner: str, target_hash: str, reason: str):
    reason = _clean_str(reason, "motivo", 500, required=True)
    root = _trip_root(store, target_hash)
    return store.append("trip.retracted", owner, {"trip_id": root, "reason": reason})


def time_report(trip: dict[str, Any], received_at: str) -> list[str]:
    """Dice dónde no coinciden los tres tiempos. No corrige ninguno."""
    notes = []
    srv = parse_ts(received_at, "received_at")
    dec = parse_ts(trip["declared_at"]["utc"], "declared_at")
    dev = trip.get("device_captured_at")
    if dev:
        devt = parse_ts(dev["utc"], "device_captured_at")
        if srv - devt > GAP_DEVICE_SERVER:
            notes.append(f"Cargado en el dispositivo {srv - devt} antes de llegar al "
                         "servidor (probable cola sin señal).")
        if devt - srv > GAP_DEVICE_SERVER:
            notes.append("El reloj del dispositivo va adelantado respecto del servidor.")
        if abs(dec - devt) > GAP_DECLARED_DEVICE:
            notes.append(f"La hora declarada difiere {abs(dec - devt)} de la hora de captura.")
    else:
        notes.append("Sin hora de dispositivo: sólo hay hora declarada y de servidor.")
    if dec > srv + GAP_DEVICE_SERVER:
        notes.append("La hora declarada es posterior a la llegada al servidor.")
    return notes


def _exif_point(store: Store, photo_sha: str | None) -> dict[str, str] | None:
    if not photo_sha:
        return None
    import json
    for e in store.entries(("blob.attached",)):
        if e.payload["sha256"] == photo_sha and e.payload.get("exif_sidecar_sha256"):
            side = json.loads(store.get_blob(e.payload["exif_sidecar_sha256"]))
            gps = side.get("fields", {}).get("GPS")
            return geo.exif_gps_to_point(gps) if gps else None
    return None


def _location_notes(store: Store, t: dict[str, Any], measure) -> list[str]:
    c = t["current"]
    return geo.location_report(c.get("declared_location"), c.get("device_location_raw"),
                               _exif_point(store, c.get("photo_sha256")), measure)


def current_trips(store: Store) -> list[dict[str, Any]]:
    """Estado actual de cada viaje con su historia completa a la vista."""
    from .registro import current_measure
    trips: dict[str, dict[str, Any]] = {}
    for e in store.entries(("trip.recorded", "trip.corrected", "trip.retracted")):
        if e.event_type == "trip.recorded":
            fields = {k: e.payload.get(k) for k in TRIP_FIELDS}
            fields["device_captured_at"] = e.payload.get("device_captured_at")
            fields["device_location_raw"] = e.payload.get("device_location_raw")
            trips[e.entry_hash] = {
                "trip_id": e.entry_hash, "seq": e.seq, "received_at": e.received_at,
                "current": fields, "retracted": None,
                "history": [{"seq": e.seq, "event": e.event_type, "hash": e.entry_hash}],
                "time_notes": time_report(fields, e.received_at),
            }
        else:
            t = trips[e.payload["trip_id"]]
            t["history"].append({"seq": e.seq, "event": e.event_type, "hash": e.entry_hash,
                                 "reason": e.payload.get("reason")})
            if e.event_type == "trip.corrected":
                t["current"].update(e.payload["changes"])
                if "declared_at" in e.payload["changes"]:
                    t["time_notes"] = time_report(t["current"], t["received_at"])
            else:
                t["retracted"] = {"seq": e.seq, "reason": e.payload["reason"]}
    measure = current_measure(store)
    for t in trips.values():
        t["location_notes"] = _location_notes(store, t, measure)
    return list(trips.values())
