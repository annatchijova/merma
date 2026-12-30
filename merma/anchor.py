"""
Anclaje externo del head de la cadena: responde "¿cuándo existía esto?".

Una cadena que controla la propia interesada prueba que no hubo edición
DESPUÉS del sellado, pero no CUÁNDO se selló. Para eso, el hash de la punta
(head) se manda a un tercero que firma la hora:

- RFC 3161 (TSA): se arma el pedido DER con la biblioteca estándar. El
  messageImprint es el propio entry_hash del head (ya es un SHA-256).
  La respuesta (token) se guarda como blob y queda un anchor.recorded.
- OpenTimestamps: enchufe previsto (OpenTimestampsAnchor); sin implementar.

Este módulo NO sale a la red salvo que se llame submit_rfc3161 con una URL
explícita. Elegir la TSA (y mandarle el hash) es decisión de la dueña.

Verificación: verificar.py comprueba que el hash anclado existe en la cadena
en ese seq y que el token contiene ese digest. La validación criptográfica
completa de la firma de la TSA se hace con openssl:

    openssl ts -verify -digest <head_hash> -in token.tsr -CAfile cacert.pem -untrusted tsa.crt
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import secrets
import urllib.request
from typing import Any

from .store import Store

SHA256_OID_DER = bytes.fromhex("0609608648016503040201")


def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, body: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(body)) + body


def _der_int(n: int) -> bytes:
    b = n.to_bytes(max(1, (n.bit_length() + 8) // 8), "big", signed=False)
    return _tlv(0x02, b)


def build_tsq(digest: bytes, nonce: int, cert_req: bool = True) -> bytes:
    if len(digest) != 32:
        raise ValueError("El digest tiene que ser SHA-256 (32 bytes).")
    alg = _tlv(0x30, SHA256_OID_DER + b"\x05\x00")
    imprint = _tlv(0x30, alg + _tlv(0x04, digest))
    body = _der_int(1) + imprint + _der_int(nonce)
    if cert_req:
        body += b"\x01\x01\xff"
    return _tlv(0x30, body)


def read_tlv(buf: bytes, i: int = 0) -> tuple[int, int, int]:
    """(tag, inicio del contenido, fin del contenido)."""
    tag = buf[i]
    ln = buf[i + 1]
    j = i + 2
    if ln & 0x80:
        k = ln & 0x7F
        ln = int.from_bytes(buf[j:j + k], "big")
        j += k
    if j + ln > len(buf):
        raise ValueError("DER truncado.")
    return tag, j, j + ln


def tsr_status(tsr: bytes) -> int:
    """PKIStatus de un TimeStampResp: 0 concedido, 1 concedido con cambios."""
    tag, s, _ = read_tlv(tsr)
    if tag != 0x30:
        raise ValueError("TimeStampResp no es SEQUENCE.")
    tag, s2, _ = read_tlv(tsr, s)          # PKIStatusInfo
    tag, a, b = read_tlv(tsr, s2)          # status INTEGER
    if tag != 0x02:
        raise ValueError("PKIStatus ausente.")
    return int.from_bytes(tsr[a:b], "big")


def submit_rfc3161(tsa_url: str, digest: bytes, timeout: int = 30) -> tuple[bytes, int]:
    nonce = secrets.randbits(63)
    req = urllib.request.Request(tsa_url, data=build_tsq(digest, nonce),
                                 headers={"Content-Type": "application/timestamp-query"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (URL explícita)
        return r.read(), nonce


def record_anchor(store: Store, owner: str, *, method: str, anchored_seq: int,
                  anchored_hash: str, token: bytes, authority: str,
                  nonce: int | None = None) -> Any:
    target = next((e for e in store.entries() if e.seq == anchored_seq), None)
    if target is None or target.entry_hash != anchored_hash:
        raise ValueError("El hash anclado no es el de ese seq en la cadena.")
    if method == "rfc3161":
        st = tsr_status(token)
        if st not in (0, 1):
            raise ValueError(f"La TSA rechazó el pedido (PKIStatus {st}).")
        if bytes.fromhex(anchored_hash) not in token:
            raise ValueError("El token no contiene el digest anclado.")
    tsha = store.put_blob(token)
    return store.append("anchor.recorded", owner, {
        "method": method, "anchored_seq": anchored_seq, "anchored_hash": anchored_hash,
        "token_sha256": tsha, "authority": authority,
        "nonce": str(nonce) if nonce is not None else None,
    })


def anchor_head_rfc3161(store: Store, owner: str, tsa_url: str):
    seq, h = store.head()
    token, nonce = submit_rfc3161(tsa_url, bytes.fromhex(h))
    return record_anchor(store, owner, method="rfc3161", anchored_seq=seq, anchored_hash=h,
                         token=token, authority=tsa_url, nonce=nonce)


class OpenTimestampsAnchor:
    """Enchufe: sellar el head en Bitcoin vía calendarios OpenTimestamps. Pendiente."""
    method = "opentimestamps"

    def stamp(self, digest: bytes) -> bytes:
        raise NotImplementedError("OpenTimestamps todavía no está implementado.")
