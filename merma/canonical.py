"""
Forma canónica: lo único que entra a un hash pasa por acá.

Tomado de la disciplina de mneme/canonical.py (misma autora, mismas reglas):

- claves ordenadas, sin espacios, UTF-8 sin escapar;
- los float se RECHAZAN: un número con decimales viaja como string;
- fechas y horas no se serializan solas: se formatean antes con format_ts.

ESTE MÓDULO ES PARTE DEL PROTOCOLO. verificar.py lo transcribe a propósito
(para que un tercero lea un solo archivo y no instale nada) y la prueba
test_verificador_coincide garantiza que las dos copias producen los mismos
bytes.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

# UTC, microsegundos, offset explícito. Ancho fijo: comparar dos strings
# equivale a comparar dos instantes.
TS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$")


def format_ts(ts: datetime) -> str:
    if ts.tzinfo is None:
        raise ValueError("Hora sin zona rechazada: todos los tiempos son UTC explícito.")
    return ts.astimezone(timezone.utc).isoformat(timespec="microseconds")


def now_ts() -> str:
    return format_ts(datetime.now(timezone.utc))


def parse_ts(value: str, field: str) -> datetime:
    """Acepta ISO 8601 CON zona. Sin zona, se rechaza: no adivinamos."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field}: hace falta una hora ISO 8601 con zona.")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field}: '{value}' no es ISO 8601.") from exc
    if dt.tzinfo is None:
        raise ValueError(f"{field}: '{value}' no tiene zona horaria; no la adivino.")
    return dt


def _norm(obj: Any, path: str) -> Any:
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, int):
        return obj
    if isinstance(obj, float):
        raise TypeError(f"{path}: float prohibido en la cadena; usá int o string.")
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                raise TypeError(f"{path}: las claves tienen que ser string.")
            out[k] = _norm(v, f"{path}.{k}")
        return out
    if isinstance(obj, (list, tuple)):
        return [_norm(v, f"{path}[{i}]") for i, v in enumerate(obj)]
    raise TypeError(f"{path}: {type(obj).__name__} no tiene forma canónica.")


def canonical_json(obj: Any) -> str:
    return json.dumps(_norm(obj, "$"), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def canonical_bytes(obj: Any) -> bytes:
    return canonical_json(obj).encode("utf-8")
