"""
Ubicación: lo declarado manda; lo del dispositivo se guarda crudo y NO se usa
para concluir nada.

Motivo, comprobado en la práctica: el GPS de un teléfono (y el EXIF de una
foto) puede marcar un lugar equivocado a varios kilómetros. Si el sistema
"dedujera" dónde estuvo alguien a partir de ese dato, convertiría un error
del teléfono en una afirmación. Por eso:

- `declared_location` (opcional) es lo que declara la dueña: texto y, si
  quiere, coordenadas.
- `device_location_raw` (opcional) es lo que dio el dispositivo o el EXIF,
  tal cual, con su fuente y precisión, marcado `verified: false`.
- Si las dos existen y difieren más de DISCREPANCY_M, el informe muestra la
  DISCREPANCIA. No elige ninguna.
- La distancia al centro de la medida se calcula SÓLO sobre la ubicación
  declarada, y se rotula así. Nunca sobre la del dispositivo.

Las coordenadas viajan como texto decimal (la cadena no admite float). El
cálculo de distancia usa float internamente y devuelve metros enteros.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

COORD = re.compile(r"^-?\d{1,3}\.\d{1,8}$")
DISCREPANCY_M = 250
SOURCES = ("navegador", "exif", "otro")


def parse_coord(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, str) or not COORD.match(value):
        raise ValueError(f"{field}: coordenada decimal como texto, ej. \"-34.60\".")
    if abs(Decimal(value)) > limit:
        raise ValueError(f"{field}: fuera de rango.")
    return value


def point(data: dict[str, Any] | None, field: str) -> dict[str, str] | None:
    if data is None:
        return None
    return {"lat": parse_coord(data.get("lat"), f"{field}.lat", 90),
            "lon": parse_coord(data.get("lon"), f"{field}.lon", 180)}


def declared_location(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not data:
        return None
    label = (data.get("label") or "").strip()[:200] or None
    coords = point(data, "declared_location") if data.get("lat") is not None else None
    if label is None and coords is None:
        return None
    return {"label": label, "coords": coords}


def device_location(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if not data:
        return None
    src = data.get("source", "navegador")
    if src not in SOURCES:
        raise ValueError(f"Fuente de ubicación desconocida: {src!r}.")
    acc = data.get("accuracy_m")
    if acc is not None and (not isinstance(acc, int) or isinstance(acc, bool) or acc < 0):
        raise ValueError("accuracy_m tiene que ser entero de metros.")
    return {"source": src, **point(data, "device_location_raw"), "accuracy_m": acc,
            "verified": False,
            "note": "dato crudo del dispositivo; no prueba dónde estuvo nadie"}


def distance_m(a: dict[str, str], b: dict[str, str]) -> int:
    la1, lo1, la2, lo2 = (math.radians(float(x)) for x in (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return int(round(2 * 6371008.8 * math.asin(math.sqrt(h))))


def exif_gps_to_point(gps: dict[str, Any]) -> dict[str, str] | None:
    """Convierte el GPS crudo del EXIF ('n/d' grados, minutos, segundos) a texto decimal."""
    try:
        def deg(vals, ref):
            f = sum((Fraction(int(v.split("/")[0]), int(v.split("/")[1])) / k
                     for v, k in zip(vals, (1, 60, 3600))), Fraction(0))
            if ref in ("S", "W"):
                f = -f
            return f"{Decimal(f.numerator) / Decimal(f.denominator):.6f}"
        return {"lat": deg(gps["GPSLatitude"], gps.get("GPSLatitudeRef")),
                "lon": deg(gps["GPSLongitude"], gps.get("GPSLongitudeRef"))}
    except (KeyError, ValueError, ZeroDivisionError, InvalidOperation, IndexError):
        return None


def location_report(declared: dict[str, Any] | None, device: dict[str, Any] | None,
                    exif_point: dict[str, str] | None,
                    measure: dict[str, Any] | None) -> list[str]:
    notes: list[str] = []
    dcoords = declared.get("coords") if declared else None
    others = []
    if device:
        others.append(("ubicación del dispositivo", {"lat": device["lat"], "lon": device["lon"]}))
    if exif_point:
        others.append(("GPS del EXIF de la foto", exif_point))
    for name, p in others:
        if dcoords:
            d = distance_m(dcoords, p)
            if d > DISCREPANCY_M:
                notes.append(f"DISCREPANCIA: la {name} difiere {d} m de la declarada. "
                             "Ese dato no está verificado y no se usa para concluir dónde estuvo.")
        else:
            notes.append(f"Hay {name} (no verificada) pero no hay coordenadas declaradas "
                         "para comparar.")
    if measure and measure.get("center") and dcoords:
        d = distance_m(dcoords, measure["center"])
        notes.append(f"Según la ubicación DECLARADA: {d} m del centro de la medida "
                     f"(radio {measure['radius_m']} m).")
    return notes
