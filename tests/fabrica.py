"""Datos SINTÉTICOS para pruebas. Nada de esto es real."""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import struct
import tempfile
from datetime import datetime, timedelta, timezone

from merma.canonical import format_ts
from merma.store import Store

KEY = b"k" * 32
T0 = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


class Reloj:
    """Reloj controlado: cada lectura avanza 1 segundo."""

    def __init__(self, start=T0):
        self.t = start

    def __call__(self):
        self.t += timedelta(seconds=1)
        return format_ts(self.t)


def store(key: bytes | None = KEY, clock=None) -> Store:
    d = tempfile.mkdtemp(prefix="merma-test-")
    s = Store(d, hmac_key=key, clock=clock or Reloj())
    s.open_ledger("ledger-prueba", "duena")
    return s


def viaje(**kw):
    base = {"declared_at": "2026-01-15T08:59:00-03:00", "mode": "colectivo",
            "line": "999", "internal_number": "0000", "destination": "Destino Ficticio 123",
            "device_captured_at": "2026-01-15T09:00:00-03:00"}
    base.update(kw)
    return base


def jpeg_con_exif() -> bytes:
    """JPEG mínimo (no decodificable como imagen) con un APP1 Exif válido."""
    make = b"FabricanteFicticio\x00"
    dto = b"2026:01:15 09:00:00\x00"
    # IFD0: 2 entradas (Make, ExifIFD ptr). Offsets desde el inicio del TIFF.
    ifd0_off = 8
    ifd0_size = 2 + 2 * 12 + 4
    exif_off = ifd0_off + ifd0_size
    exif_size = 2 + 1 * 12 + 4
    data_off = exif_off + exif_size
    make_off = data_off
    dto_off = make_off + len(make)
    tiff = b"II" + struct.pack("<HI", 42, ifd0_off)
    tiff += struct.pack("<H", 2)
    tiff += struct.pack("<HHII", 0x010F, 2, len(make), make_off)
    tiff += struct.pack("<HHII", 0x8769, 4, 1, exif_off)
    tiff += struct.pack("<I", 0)
    tiff += struct.pack("<H", 1)
    tiff += struct.pack("<HHII", 0x9003, 2, len(dto), dto_off)
    tiff += struct.pack("<I", 0)
    tiff += make + dto
    app1 = b"Exif\x00\x00" + tiff
    return b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + b"\xff\xd9"


def eml() -> bytes:
    return (b"Message-ID: <sintetico-1@ejemplo.invalid>\r\n"
            b"Date: Thu, 15 Jan 2026 10:00:00 -0300\r\n"
            b"From: Remitente Ficticio <remitente@ejemplo.invalid>\r\n"
            b"To: Destinataria Ficticia <dest@ejemplo.invalid>\r\n"
            b"Subject: Mensaje de prueba\r\n\r\n"
            b"Primer parrafo.\r\n\r\nSegundo parrafo.\r\n")


def pdf(pages: int = 3) -> bytes:
    objs = b"".join(b"%d 0 obj<</Type /Page>>endobj\n" % (i + 2) for i in range(pages))
    return b"%PDF-1.4\n1 0 obj<</Type /Pages /Count 3>>endobj\n" + objs + b"%%EOF\n"


def tsr_falso(digest: bytes, nonce: int | None = None, gen_time: str = "20261230142940Z") -> bytes:
    """TimeStampResp sintético con un TSTInfo real adentro.

    No lleva firma: sirve para ejercitar el parser y las comprobaciones de
    digest y nonce, no para simular una TSA. La firma se valida aparte con
    openssl, y el código lo declara así.
    """
    from merma.anchor import SHA256_OID_DER, TSTINFO_OID_DER, _der_int, _tlv

    alg = _tlv(0x30, SHA256_OID_DER + b"\x05\x00")
    imprint = _tlv(0x30, alg + _tlv(0x04, digest))
    policy = bytes.fromhex("06062b0601040101")
    tstinfo_body = (_der_int(1) + policy + imprint + _der_int(7)
                    + _tlv(0x18, gen_time.encode("ascii")))
    if nonce is not None:
        tstinfo_body += _der_int(nonce)
    tstinfo = _tlv(0x30, tstinfo_body)

    # encapContentInfo: id-ct-TSTInfo + [0] EXPLICIT OCTET STRING
    encap = _tlv(0x30, TSTINFO_OID_DER + _tlv(0xA0, _tlv(0x04, tstinfo)))
    signed_data = _tlv(0x30, _der_int(3) + _tlv(0x31, b"") + encap)
    content_info = _tlv(0x30, bytes.fromhex("06092a864886f70d010702")
                        + _tlv(0xA0, signed_data))
    status = _tlv(0x30, _der_int(0))
    return _tlv(0x30, status + content_info)


class TranscriptorFalso:
    engine = "falso"

    def transcribe(self, audio, suffix):
        return {"engine": "falso", "model": "ninguno", "params": {"t": "0"}, "language": "es",
                "segments": [{"start_ms": 0, "end_ms": 1500, "text": "texto sintetico"}]}


def jpeg_con_gps(lat=(10, 3, 0), lat_ref=b"S", lon=(20, 0, 0), lon_ref=b"W") -> bytes:
    """JPEG mínimo con IFD de GPS. Coordenadas ficticias en el océano."""
    ifd0_off = 8
    ifd0_size = 2 + 12 + 4
    gps_off = ifd0_off + ifd0_size
    gps_size = 2 + 4 * 12 + 4
    data_off = gps_off + gps_size
    lat_off, lon_off = data_off, data_off + 24
    rat = lambda t: b"".join(struct.pack("<II", v, 1) for v in t)
    tiff = b"II" + struct.pack("<HI", 42, ifd0_off)
    tiff += struct.pack("<H", 1) + struct.pack("<HHII", 0x8825, 4, 1, gps_off) + struct.pack("<I", 0)
    tiff += struct.pack("<H", 4)
    tiff += struct.pack("<HHI", 0x0001, 2, 2) + lat_ref + b"\x00\x00\x00"
    tiff += struct.pack("<HHII", 0x0002, 5, 3, lat_off)
    tiff += struct.pack("<HHI", 0x0003, 2, 2) + lon_ref + b"\x00\x00\x00"
    tiff += struct.pack("<HHII", 0x0004, 5, 3, lon_off)
    tiff += struct.pack("<I", 0)
    tiff += rat(lat) + rat(lon)
    app1 = b"Exif\x00\x00" + tiff
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + b"\xff\xd9"
