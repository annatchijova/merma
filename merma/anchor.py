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

import argparse
import os
import secrets
import urllib.request
from pathlib import Path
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


# --- lectura del TSTInfo ------------------------------------------------
# El token prueba la fecha, pero si nadie lo lee la fecha no está en el
# expediente: queda un blob que hay que abrir con openssl. Acá se extraen los
# tres campos que importan y se comprueban contra lo que se pidió.

TSTINFO_OID_DER = bytes.fromhex("060b2a864886f70d0109100104")  # id-ct-TSTInfo


def iter_der(buf: bytes, i: int = 0, end: int | None = None):
    """Recorre los TLV de un nivel: (tag, inicio, fin)."""
    end = len(buf) if end is None else end
    while i < end:
        tag, s, e = read_tlv(buf, i)
        yield tag, s, e
        i = e


def _find_tstinfo(buf: bytes) -> bytes:
    """Busca el eContent del id-ct-TSTInfo, bajando por la estructura CMS."""
    def walk(b: bytes, i: int, end: int, depth: int):
        if depth > 12:
            return None
        for tag, s, e in iter_der(b, i, end):
            if tag == 0x06 and b[s:e] == TSTINFO_OID_DER[2:]:
                # El hermano siguiente es [0] EXPLICIT OCTET STRING con el TSTInfo.
                rest = list(iter_der(b, e, end))
                if rest and rest[0][0] == 0xA0:
                    _, s0, e0 = rest[0]
                    inner = list(iter_der(b, s0, e0))
                    if inner and inner[0][0] == 0x04:
                        _, s1, e1 = inner[0]
                        return b[s1:e1]
            if tag & 0x20:                      # constructed: seguir bajando
                got = walk(b, s, e, depth + 1)
                if got is not None:
                    return got
        return None

    out = walk(buf, 0, len(buf), 0)
    if out is None:
        raise ValueError("El token no contiene un TSTInfo legible.")
    return out


def parse_tstinfo(tsr: bytes) -> dict[str, Any]:
    """version, hash del messageImprint, serie, genTime y nonce del token."""
    info = _find_tstinfo(tsr)
    outer = list(iter_der(info))
    if len(outer) != 1 or outer[0][0] != 0x30:
        raise ValueError("TSTInfo no es un SEQUENCE.")
    fields = list(iter_der(info, outer[0][1], outer[0][2]))
    if len(fields) < 5 or fields[0][0] != 0x02:
        raise ValueError("TSTInfo con forma inesperada.")
    _, vs, ve = fields[0]
    _, ps, pe = fields[1]
    imp_tag, imp_s, imp_e = fields[2]
    if imp_tag != 0x30:
        raise ValueError("messageImprint ausente.")
    imp = list(iter_der(info, imp_s, imp_e))
    alg = list(iter_der(info, imp[0][1], imp[0][2]))
    digest_tag, ds, de = imp[1]
    if digest_tag != 0x04:
        raise ValueError("El messageImprint no trae OCTET STRING.")
    _, ss, se = fields[3]
    gt_tag, gs, ge = fields[4]
    if gt_tag != 0x18:
        raise ValueError("genTime ausente.")
    nonce = None
    for tag, a, b in fields[5:]:
        if tag == 0x02:                          # nonce (el único INTEGER suelto)
            nonce = int.from_bytes(info[a:b], "big")
    return {
        "version": int.from_bytes(info[vs:ve], "big"),
        "policy_oid_der": info[ps:pe].hex(),
        "hash_algorithm_oid_der": info[alg[0][1]:alg[0][2]].hex() if alg else None,
        "message_imprint": info[ds:de].hex(),
        "serial": int.from_bytes(info[ss:se], "big"),
        "gen_time": info[gs:ge].decode("ascii"),
        "nonce": nonce,
    }


SHA256_OID_BARE = SHA256_OID_DER[2:].hex()


def check_token(token: bytes, *, digest_hex: str, nonce: int | None) -> dict[str, Any]:
    """Comprueba que el token responda a ESTE pedido, y devuelve lo leído.

    No valida la firma de la TSA: eso se hace con `openssl ts -verify`, y está
    declarado así en el informe. Lo que sí se comprueba es que el sello sea
    por este digest, con SHA-256, y que conteste al nonce que se mandó: sin
    esa última comprobación el nonce es decorativo y un token viejo pasa.
    """
    info = parse_tstinfo(token)
    if info["message_imprint"] != digest_hex:
        raise ValueError("El sello es de otro digest.")
    if info["hash_algorithm_oid_der"] != SHA256_OID_BARE:
        raise ValueError("El sello no declara SHA-256.")
    if nonce is not None and info["nonce"] != nonce:
        raise ValueError("El token no responde al nonce enviado (¿respuesta repetida?).")
    return info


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
    stamped: dict[str, Any] = {}
    if method == "rfc3161":
        st = tsr_status(token)
        if st not in (0, 1):
            raise ValueError(f"La TSA rechazó el pedido (PKIStatus {st}).")
        info = check_token(token, digest_hex=anchored_hash, nonce=nonce)
        # La hora la afirma la TSA, no esta máquina: por eso va rotulada.
        stamped = {
            "gen_time_declarado_por_la_tsa": info["gen_time"],
            "serial": str(info["serial"]),
            "policy_oid_der": info["policy_oid_der"],
            "firma_validada_aqui": False,
        }
    tsha = store.put_blob(token)
    return store.append("anchor.recorded", owner, {
        "method": method, "anchored_seq": anchored_seq, "anchored_hash": anchored_hash,
        "token_sha256": tsha, "authority": authority,
        "nonce": str(nonce) if nonce is not None else None,
        **stamped,
    })


def anchor_head_rfc3161(store: Store, owner: str, tsa_url: str):
    seq, h = store.head()
    token, nonce = submit_rfc3161(tsa_url, bytes.fromhex(h))
    return record_anchor(store, owner, method="rfc3161", anchored_seq=seq, anchored_hash=h,
                         token=token, authority=tsa_url, nonce=nonce)


# Sus raíces están en el almacén de certificados común: un tercero valida la
# firma con openssl sin pedirle nada a nadie.
TSA_URLS = ("http://timestamp.digicert.com", "http://timestamp.sectigo.com")


def anchor_daily(store: Store, owner: str, tsa_urls=TSA_URLS, anchor=anchor_head_rfc3161):
    """Ancla el head si hay algo nuevo desde el último anclaje; si no, None.

    Prueba las TSA en orden. Si ninguna responde, falla en voz alta: un
    anclaje que no ocurrió no puede parecer hecho.
    """
    last = None
    for last in store.entries():
        pass
    if last is None:
        raise ValueError("El registro está vacío: no hay nada que anclar.")
    if last.event_type == "anchor.recorded":
        return None
    failures = []
    for url in tsa_urls:
        try:
            return anchor(store, owner, url)
        except (OSError, ValueError, IndexError) as exc:
            failures.append(f"{url}: {exc}")
    raise RuntimeError("Ninguna TSA selló el head. " + " | ".join(failures))


class OpenTimestampsAnchor:
    """Enchufe: sellar el head en Bitcoin vía calendarios OpenTimestamps. Pendiente."""
    method = "opentimestamps"

    def stamp(self, digest: bytes) -> bytes:
        raise NotImplementedError("OpenTimestamps todavía no está implementado.")


def main() -> None:
    """Una corrida del anclaje diario: python3 -m merma.anchor --data CARPETA"""
    ap = argparse.ArgumentParser(description="Ancla el head si hay algo nuevo.")
    ap.add_argument("--data", required=True)
    ap.add_argument("--tsa", action="append", help="URL de una TSA; se puede repetir")
    a = ap.parse_args()
    if not (Path(a.data) / "ledger.sqlite3").exists():
        raise SystemExit(f"No hay ningún registro en {a.data}.")
    key_file = os.environ.get("MERMA_HMAC_KEY_FILE")
    store = Store(a.data, hmac_key=Path(key_file).read_bytes() if key_file else None)
    opened = next(store.entries(("ledger.opened",)), None)
    if opened is None:
        raise SystemExit("El registro todavía no está abierto.")
    if (opened.payload["hmac_mode"] == "hash+hmac") != (store.key is not None):
        raise SystemExit("MERMA_HMAC_KEY_FILE no se corresponde con cómo se abrió el registro.")
    if not store.verify().ok:
        raise SystemExit("La cadena no verifica: no se ancla.")
    try:
        e = anchor_daily(store, opened.actor, a.tsa or TSA_URLS)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    print("Nada nuevo desde el último anclaje." if e is None else
          f"Anclado el seq {e.payload['anchored_seq']} por {e.payload['authority']}: "
          f"{e.payload['gen_time_declarado_por_la_tsa']}")


if __name__ == "__main__":
    main()
