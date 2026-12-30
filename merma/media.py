"""
Adjuntos (fotos y otros archivos): hash sí, conclusión no.

- El original se guarda byte a byte (store.put_blob). Nunca se re-comprime,
  ni se rota, ni se le sacan metadatos.
- El EXIF se extrae a un JSON APARTE (sidecar) que también se guarda por
  hash. El evento sella los dos hashes; el sidecar es un derivado con
  nombre y versión del extractor.
- Límite explícito, escrito en el propio sidecar: una foto prueba que ESE
  archivo existía con ESE contenido cuando se registró. No prueba dónde ni
  cuándo se tomó. Un GPS en el EXIF es un dato más, no una ubicación probada.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import struct
from typing import Any

from .canonical import canonical_bytes
from .store import Store

EXTRACTOR = "merma.media.exif_minimo/1"
LIMITS = ("Este archivo prueba que el contenido existía al registrarse. "
          "No prueba dónde ni cuándo se tomó la foto; el EXIF lo escribe el "
          "dispositivo y se puede editar.")

_TAGS_IFD0 = {0x010F: "Make", 0x0110: "Model", 0x0131: "Software", 0x0132: "DateTime"}
_TAGS_EXIF = {0x9003: "DateTimeOriginal", 0x9004: "DateTimeDigitized",
              0x9010: "OffsetTime", 0x9011: "OffsetTimeOriginal"}
_TAGS_GPS = {0x0001: "GPSLatitudeRef", 0x0002: "GPSLatitude",
             0x0003: "GPSLongitudeRef", 0x0004: "GPSLongitude",
             0x0007: "GPSTimeStamp", 0x001D: "GPSDateStamp"}


def _find_exif_tiff(data: bytes) -> bytes | None:
    if not data.startswith(b"\xff\xd8"):
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker in (0xD9, 0xDA):  # fin de imagen / inicio de datos comprimidos
            return None
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        seg = data[i + 4:i + 2 + size]
        if marker == 0xE1 and seg.startswith(b"Exif\x00\x00"):
            return seg[6:]
        i += 2 + size
    return None


def _read_ifd(tiff: bytes, off: int, end: str, names: dict[int, str]) -> tuple[dict, dict]:
    """Devuelve (valores conocidos, punteros a sub-IFD). Racionales como 'n/d'."""
    vals: dict[str, Any] = {}
    ptrs: dict[int, int] = {}
    if off + 2 > len(tiff):
        return vals, ptrs
    (count,) = struct.unpack(end + "H", tiff[off:off + 2])
    for k in range(min(count, 512)):
        p = off + 2 + 12 * k
        if p + 12 > len(tiff):
            break
        tag, typ, n = struct.unpack(end + "HHI", tiff[p:p + 8])
        raw = tiff[p + 8:p + 12]
        if tag in (0x8769, 0x8825):
            ptrs[tag] = struct.unpack(end + "I", raw)[0]
            continue
        if tag not in names:
            continue
        size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1}.get(typ)
        if size is None:
            continue
        blen = size * n
        body = raw[:blen] if blen <= 4 else tiff[struct.unpack(end + "I", raw)[0]:][:blen]
        if typ == 2:
            vals[names[tag]] = body.split(b"\x00", 1)[0].decode("ascii", "replace")
        elif typ == 5:
            rs = [struct.unpack(end + "II", body[j:j + 8]) for j in range(0, len(body), 8)]
            vals[names[tag]] = [f"{a}/{b}" for a, b in rs]
        elif typ == 3:
            vals[names[tag]] = list(struct.unpack(end + "H" * n, body))
        elif typ == 4:
            vals[names[tag]] = list(struct.unpack(end + "I" * n, body))
        else:
            vals[names[tag]] = body.hex()
    return vals, ptrs


def extract_exif(data: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {"extractor": EXTRACTOR, "limits": LIMITS,
                           "found": False, "fields": {}, "gps_present": False}
    try:
        tiff = _find_exif_tiff(data)
        if not tiff or len(tiff) < 8:
            return out
        end = {b"II": "<", b"MM": ">"}.get(tiff[:2])
        if end is None:
            out["error"] = "cabecera TIFF desconocida"
            return out
        (ifd0,) = struct.unpack(end + "I", tiff[4:8])
        vals, ptrs = _read_ifd(tiff, ifd0, end, _TAGS_IFD0)
        if 0x8769 in ptrs:
            vals.update(_read_ifd(tiff, ptrs[0x8769], end, _TAGS_EXIF)[0])
        if 0x8825 in ptrs:
            gps = _read_ifd(tiff, ptrs[0x8825], end, _TAGS_GPS)[0]
            if gps:
                out["gps_present"] = True
                vals["GPS"] = gps
        out["found"] = True
        out["fields"] = vals
    except (struct.error, IndexError, ValueError) as exc:
        out["error"] = f"EXIF ilegible: {exc}"
    return out


ROLES = ("foto_viaje", "grabacion_audio", "grabacion_video", "comprobante", "otro")


def attach_file(store: Store, owner: str, data: bytes, *, original_name: str,
                media_type: str, role: str = "foto_viaje"):
    """Fotos, grabaciones crudas de audio o video, comprobantes: todos byte a byte."""
    if not data:
        raise ValueError("Archivo vacío.")
    if role not in ROLES:
        raise ValueError(f"Rol de archivo desconocido: {role!r}.")
    sha = store.put_blob(data)
    for e in store.entries(("blob.attached",)):
        if e.payload["sha256"] == sha:
            return e  # el mismo archivo ya está registrado: no se duplica
    sidecar_sha = None
    if media_type in ("image/jpeg", "image/jpg") or data.startswith(b"\xff\xd8"):
        sidecar_sha = store.put_blob(canonical_bytes(extract_exif(data)))
    return store.append("blob.attached", owner, {
        "sha256": sha, "size": len(data), "media_type": media_type,
        "original_name": original_name[:255], "role": role,
        "exif_sidecar_sha256": sidecar_sha,
    })
