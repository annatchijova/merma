# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

#!/usr/bin/env python3
"""
Verificador independiente de merma-expediente.

Un solo archivo, sólo biblioteca estándar de Python 3.10+, sin red, sin el
servidor y sin importar el código de la aplicación. Si para dar OK hiciera
falta el código de la app, no serviría como verificación independiente.

La lógica de forma canónica y de hash está TRANSCRITA a propósito desde
merma/canonical.py y merma/chain.py. La prueba test_verificador_coincide
garantiza que las dos copias dan los mismos bytes.

Uso:
    python3 verificar.py paquete/bundle.json
    python3 verificar.py paquete/bundle.json --blobs paquete/blobs
    python3 verificar.py paquete/bundle.json --hmac-key-file clave.bin
    python3 verificar.py paquete/bundle.json --json

Qué comprueba:
  1. Cadena: génesis ligada al registro, seq denso, enlace, recálculo de
     cada hash, HMAC (si se da la clave), vocabulario cerrado, reloj del
     servidor que no retrocede.
  2. Referencias: cada corrección apunta a un evento anterior que existe;
     cada cita, a un documento ingresado; cada foto de un viaje, a un
     adjunto registrado; cada token canjeado, a uno emitido.
  3. Archivos (con --blobs): cada archivo referenciado existe y su SHA-256
     coincide.
  4. Anclajes: el hash anclado es el de ese seq; con --blobs, el token de la
     TSA contiene ese digest. La firma de la TSA se valida aparte con openssl.

Lo que NO comprueba (y lo dice): que lo declarado sea verdad, dónde se tomó
una foto, ni la firma criptográfica de la TSA.

Códigos de salida: 0 todo bien, 1 hay errores, 2 no se pudo leer la entrada.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import sys
from pathlib import Path

GENESIS_PREFIX = b"merma-expediente/v1/genesis\x00"
TS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$")
EVENT_TYPES = {
    "ledger.opened", "trip.recorded", "trip.corrected", "trip.retracted",
    "blob.attached", "doc.ingested", "citation.added", "citation.corrected",
    "transcript.attached", "reader.approved", "reader.revoked", "token.issued",
    "token.redeemed", "read.logged", "export.made", "anchor.recorded",
    "measure.configured", "missed.recorded", "expense.recorded",
    "period.closed", "backfill.opened", "backfill.closed",
    "record.corrected", "record.retracted",
}

# Vocabulario cerrado de atribución. Se valida aca y no solo en la app: si el
# verificador independiente no lo comprueba, el resumen por atribucion es la
# duena afirmando algo sobre sus propios datos, no un computo verificable.
ATTRIBUTIONS = {"transporte", "miedo", "salud", "dinero", "otro", "indeterminado"}
CONFIDENCE = {"documentada", "estimada"}
DATE_SOURCES = {"comprobante", "mensaje", "agenda", "memoria"}
BLOB_FIELDS = ("sha256", "exif_sidecar_sha256", "transcript_sha256", "token_sha256",
               "receipt_sha256", "photo_sha256")


def _norm(obj, path):
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        raise TypeError(f"{path}: float prohibido")
    if isinstance(obj, dict):
        for k in obj:
            if not isinstance(k, str):
                raise TypeError(f"{path}: clave no string")
        return {k: _norm(v, f"{path}.{k}") for k, v in obj.items()}
    if isinstance(obj, list):
        return [_norm(v, f"{path}[{i}]") for i, v in enumerate(obj)]
    raise TypeError(f"{path}: tipo sin forma canónica")


def canonical_bytes(obj) -> bytes:
    return json.dumps(_norm(obj, "$"), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


# --- lectura minima de un token RFC 3161 --------------------------------
# Transcrito a proposito desde merma/anchor.py, igual que la forma canonica:
# si para dar la fecha hiciera falta el codigo de la app, no seria una
# verificacion independiente. La prueba test_verificador_coincide fija que
# las dos copias lean lo mismo.

TSTINFO_OID = bytes.fromhex("2a864886f70d0109100104")
SHA256_OID = bytes.fromhex("608648016503040201")


def _tlvs(buf, i=0, end=None):
    end = len(buf) if end is None else end
    while i < end:
        tag = buf[i]
        ln = buf[i + 1]
        j = i + 2
        if ln & 0x80:
            k = ln & 0x7F
            ln = int.from_bytes(buf[j:j + k], "big")
            j += k
        if j + ln > len(buf):
            raise ValueError("DER truncado.")
        yield tag, j, j + ln
        i = j + ln


def _find_tstinfo(buf, i=0, end=None, depth=0):
    end = len(buf) if end is None else end
    if depth > 12:
        return None
    for tag, s, e in _tlvs(buf, i, end):
        if tag == 0x06 and buf[s:e] == TSTINFO_OID:
            rest = list(_tlvs(buf, e, end))
            if rest and rest[0][0] == 0xA0:
                inner = list(_tlvs(buf, rest[0][1], rest[0][2]))
                if inner and inner[0][0] == 0x04:
                    return buf[inner[0][1]:inner[0][2]]
        if tag & 0x20:
            got = _find_tstinfo(buf, s, e, depth + 1)
            if got is not None:
                return got
    return None


def read_token(data):
    """(digest sellado, genTime, nonce) o None si el token no es legible."""
    try:
        info = _find_tstinfo(data)
        if info is None:
            return None
        outer = list(_tlvs(info))
        f = list(_tlvs(info, outer[0][1], outer[0][2]))
        imp = list(_tlvs(info, f[2][1], f[2][2]))
        alg = list(_tlvs(info, imp[0][1], imp[0][2]))
        nonce = None
        for tag, a, b in f[5:]:
            if tag == 0x02:
                nonce = int.from_bytes(info[a:b], "big")
        return {"digest": info[imp[1][1]:imp[1][2]].hex(),
                "sha256": info[alg[0][1]:alg[0][2]] == SHA256_OID,
                "gen_time": info[f[4][1]:f[4][2]].decode("ascii", "replace"),
                "nonce": nonce}
    except (ValueError, IndexError, KeyError):
        return None


# Campo que lleva la fecha declarada de cada tipo de hecho.
DATED = {"trip.recorded": "declared_at", "missed.recorded": "planned_at",
         "expense.recorded": "spent_at"}


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _utc(v) -> str:
    u = _dict(v).get("utc")
    return u if isinstance(u, str) else ""


def in_force(measure, when: str):
    """Regia la medida en esa fecha? None si no se declaro ventana."""
    vf, vu = _utc(_dict(measure).get("valid_from")), _utc(_dict(measure).get("valid_until"))
    if not vf and not vu:
        return None
    return not ((vf and when < vf) or (vu and when > vu))


def is_hex64(v) -> bool:
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def verify(bundle: dict, key: bytes | None = None, blobs: Path | None = None) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    lid = bundle.get("ledger_id")
    entries = bundle.get("entries") or []
    if not isinstance(lid, str) or not lid:
        return {"ok": False, "errors": ["Falta ledger_id."], "warnings": [], "entries": 0}
    prev = hashlib.sha256(GENESIS_PREFIX + lid.encode("utf-8")).hexdigest()
    last_ts = None
    by_hash: dict[str, dict] = {}
    by_seq: dict[int, str] = {}
    docs, cits, attached, tokens = set(), set(), set(), set()
    missed: dict[str, dict] = {}            # estado vigente de cada evento perdido
    dated: dict[str, tuple[int, str]] = {}  # fecha declarada vigente de cada hecho
    negatives: list[tuple[int, str, str]] = []

    for i, item in enumerate(entries):
        env = item.get("envelope") or {}
        w = f"seq {env.get('seq', '?')}"
        p = env.get("payload") if isinstance(env.get("payload"), dict) else {}
        et = env.get("event_type")
        if env.get("ledger_id") != lid:
            errors.append(f"{w}: pertenece a otro registro.")
        if env.get("seq") != i:
            errors.append(f"{w}: seq no denso (se esperaba {i}).")
        if env.get("prev_hash") != prev:
            errors.append(f"{w}: no enlaza con la entrada anterior.")
        if et not in EVENT_TYPES:
            errors.append(f"{w}: tipo de evento desconocido {et!r}.")
        if (i == 0) != (et == "ledger.opened"):
            errors.append(f"{w}: ledger.opened tiene que ser el seq 0 y sólo ése.")
        ts = env.get("received_at")
        if not isinstance(ts, str) or not TS_PATTERN.match(ts):
            errors.append(f"{w}: received_at no canónico.")
        else:
            if last_ts and ts < last_ts:
                errors.append(f"{w}: el reloj del servidor retrocede.")
            last_ts = ts
        try:
            h = hashlib.sha256(canonical_bytes(env)).hexdigest()
        except TypeError as exc:
            errors.append(f"{w}: sobre sin forma canónica ({exc}).")
            h = None
        claimed = item.get("entry_hash")
        if h is not None and h != claimed:
            errors.append(f"{w}: el contenido no coincide con su hash (edición detectada).")
        if key is not None:
            given = item.get("entry_hmac")
            try:
                want = hmac.new(key, (claimed or "").encode("ascii"), "sha256").hexdigest()
            except UnicodeEncodeError:
                want = None
            if not isinstance(given, str) or not given.isascii() or want is None \
                    or not hmac.compare_digest(want, given):
                errors.append(f"{w}: HMAC inválido (cadena recalculada sin la clave, o clave equivocada).")
        prev = claimed if is_hex64(claimed) else (h or "")

        # --- referencias: sólo hacia atrás ---
        if et in ("trip.corrected", "trip.retracted"):
            if p.get("trip_id") not in by_hash or by_hash[p["trip_id"]]["event_type"] != "trip.recorded":
                errors.append(f"{w}: corrige un viaje que no existe antes en la cadena.")
            if et == "trip.corrected" and p.get("corrects") not in by_hash:
                errors.append(f"{w}: 'corrects' no apunta a un evento anterior.")
        if et in ("trip.recorded", "trip.corrected"):
            ph = p.get("photo_sha256") if et == "trip.recorded" else (p.get("changes") or {}).get("photo_sha256")
            if ph and ph not in attached:
                errors.append(f"{w}: la foto no fue adjuntada antes.")
        if et == "blob.attached":
            attached.add(p.get("sha256"))
        if et == "doc.ingested":
            docs.add(p.get("doc_id"))
        if et == "citation.added":
            if p.get("doc_id") not in docs:
                errors.append(f"{w}: cita un documento que no está ingresado.")
            cits.add(p.get("citation_id"))
        if et == "citation.corrected" and p.get("citation_id") not in cits:
            errors.append(f"{w}: corrige una cita inexistente.")
        if et == "transcript.attached" and p.get("doc_id") not in docs:
            errors.append(f"{w}: transcribe un documento no ingresado.")
        if et == "token.issued":
            tokens.add(p.get("token_sha256"))
        if et == "token.redeemed" and p.get("token_sha256") not in tokens:
            errors.append(f"{w}: canjea un token que nunca se emitió.")
        if et in ("missed.recorded", "expense.recorded", "record.corrected"):
            body = p.get("changes") if et == "record.corrected" else p
            body = body if isinstance(body, dict) else {}
            if "attribution" in body and body["attribution"] not in ATTRIBUTIONS:
                errors.append(f"{w}: atribucion fuera del vocabulario cerrado.")
            if "confidence" in body and body["confidence"] not in CONFIDENCE:
                errors.append(f"{w}: confianza fuera del vocabulario cerrado.")
            if "date_source" in body and body["date_source"] not in DATE_SOURCES:
                errors.append(f"{w}: fuente de la fecha fuera del vocabulario cerrado.")
        if et == "missed.recorded" or (et == "record.corrected" and p.get("target") in missed):
            # El vinculo con la medida es derivado de la atribucion: si no es
            # 'transporte' no puede haber vinculo, y si lo es tiene que haberlo.
            # Se comprueba sobre el estado vigente, tambien despues de corregir.
            st = dict(p) if et == "missed.recorded" else {**missed[p["target"]], **_dict(p.get("changes"))}
            missed[claimed if et == "missed.recorded" else p["target"]] = st
            linked = st.get("attribution") == "transporte"
            if linked != bool(st.get("measure_hash")):
                errors.append(f"{w}: el vinculo con la medida no se corresponde "
                              f"con la atribucion declarada.")
            elif linked:
                m = by_hash.get(st["measure_hash"])
                if m is None or m.get("event_type") != "measure.configured":
                    errors.append(f"{w}: se vincula a una medida que no existe antes.")
                elif st.get("measure_in_force") != in_force(m["payload"], _utc(st.get("planned_at"))):
                    errors.append(f"{w}: la vigencia declarada no se corresponde con las "
                                  f"fechas de la medida.")
        # --- fechas declaradas vigentes ---
        if et in DATED:
            dated[claimed] = (i, _utc(p.get(DATED[et])))
        elif et in ("trip.corrected", "record.corrected"):
            tgt_hash = p.get("trip_id") or p.get("target")
            for f in DATED.values():
                if tgt_hash in dated and f in _dict(p.get("changes")):
                    dated[tgt_hash] = (dated[tgt_hash][0], _utc(p["changes"][f]))
        elif et in ("trip.retracted", "record.retracted"):
            dated.pop(p.get("trip_id") or p.get("target"), None)
        if et == "period.closed":
            negatives.append((i, _utc(p.get("period_from")), _utc(p.get("period_to"))))
        if et == "backfill.closed":
            tgt = by_hash.get(p.get("opened"))
            if tgt is None or tgt.get("event_type") != "backfill.opened":
                errors.append(f"{w}: cierra una carga retrospectiva que no existe antes.")
            else:
                lo, hi = (_utc(tgt["payload"].get(k)) for k in ("period_from", "period_to"))
                block = [d for s_, d in dated.values() if s_ > tgt.get("seq", 0)]
                inside = sum(1 for d in block if lo <= d <= hi)
                if (p.get("entries"), p.get("outside_period")) != (inside, len(block) - inside):
                    errors.append(f"{w}: la cuenta de la carga retrospectiva no coincide "
                                  f"con lo cargado.")
        if et in ("missed.recorded", "expense.recorded", "record.corrected"):
            body = p.get("changes") if et == "record.corrected" else p
            body = body if isinstance(body, dict) else {}
            for h in (body.get("evidence") or []) + ([body["receipt_sha256"]] if body.get("receipt_sha256") else []):
                if h not in attached:
                    errors.append(f"{w}: cita una prueba o comprobante no adjuntado antes.")
            rel = body.get("related_to")
            if rel and (rel not in by_hash or by_hash[rel]["event_type"] not in ("trip.recorded", "missed.recorded")):
                errors.append(f"{w}: related_to no apunta a un viaje o evento perdido anterior.")
        if et in ("record.corrected", "record.retracted"):
            tgt = by_hash.get(p.get("target"))
            if tgt is None or tgt["event_type"] not in ("missed.recorded", "expense.recorded"):
                errors.append(f"{w}: corrige o retira algo que no existe antes en la cadena.")
        if et == "anchor.recorded":
            if by_seq.get(p.get("anchored_seq")) != p.get("anchored_hash"):
                errors.append(f"{w}: el hash anclado no es el de ese seq.")
        if claimed:
            by_hash[claimed] = env
            by_seq[i] = claimed

    for seq, lo, hi in negatives:
        n = sum(1 for _, d in dated.values() if lo <= d <= hi)
        if n:
            warnings.append(f"seq {seq}: un parte negativo afirma que no hubo nada, y hay "
                            f"{n} hechos vigentes con fecha en ese periodo.")

    head = bundle.get("head") or {}
    if entries and head.get("entry_hash") != prev:
        errors.append("El head declarado no coincide con la última entrada.")

    blobs_checked = 0
    stamped: list = []
    if blobs is not None:
        for item in entries:
            p = item.get("envelope", {}).get("payload") or {}
            pairs = [(f, p.get(f)) for f in BLOB_FIELDS] + [("evidence", h) for h in (p.get("evidence") or [])]
            for f, sha in pairs:
                if not is_hex64(sha):
                    continue
                # En token.issued/redeemed es el hash de una credencial, no un archivo.
                if (f == "token_sha256" and (item.get("envelope") or {}).get("event_type")
                        in ("token.issued", "token.redeemed")):
                    continue
                path = blobs / sha[:2] / sha
                if not path.is_file():
                    errors.append(f"Falta el archivo {sha}.")
                    continue
                data = path.read_bytes()
                blobs_checked += 1
                if hashlib.sha256(data).hexdigest() != sha:
                    errors.append(f"El archivo {sha} fue modificado.")
                if (f == "token_sha256"
                        and (item.get("envelope") or {}).get("event_type") == "anchor.recorded"
                        and p.get("method") == "rfc3161"):
                    anchored = p.get("anchored_hash")
                    tok = read_token(data)
                    if not is_hex64(anchored):
                        errors.append(f"El anclaje {sha} declara un hash mal formado.")
                    elif tok is None:
                        errors.append(f"El token de anclaje {sha} no es legible como RFC 3161.")
                    elif tok["digest"] != anchored:
                        errors.append(f"El token de anclaje {sha} sella otro digest.")
                    elif not tok["sha256"]:
                        errors.append(f"El token de anclaje {sha} no declara SHA-256.")
                    elif p.get("nonce") is not None and str(tok["nonce"]) != p["nonce"]:
                        errors.append(f"El token de anclaje {sha} no responde al nonce registrado.")
                    else:
                        declared = p.get("gen_time_declarado_por_la_tsa")
                        if declared and declared != tok["gen_time"]:
                            errors.append(f"El anclaje {sha} declara una hora distinta "
                                          f"de la del token.")
                        stamped.append((p.get("anchored_seq"), tok["gen_time"],
                                        p.get("authority")))
    else:
        warnings.append("Sin --blobs: no se comprobaron los archivos.")
    if key is None:
        warnings.append("Sin clave HMAC: integridad interna comprobada; no descarta que alguien "
                        "haya recalculado la cadena entera. Para eso están el HMAC y los anclajes.")
    anchors = [e["envelope"]["payload"] for e in entries
               if e.get("envelope", {}).get("event_type") == "anchor.recorded"]
    if not anchors:
        warnings.append("Sin anclajes externos: nada prueba desde CUÁNDO existe esta cadena.")
    warnings.append("La firma de la TSA se valida aparte: openssl ts -verify (ver docs).")
    for seq, gt, who in sorted(stamped):
        warnings.append(f"Sellado: el hash del seq {seq} existia el {gt} segun {who} "
                        f"(firma de la TSA no validada aqui: openssl ts -verify).")
    return {"ok": not errors, "entries": len(entries), "head": prev if entries else None,
            "blobs_checked": blobs_checked, "anchors": len(anchors),
            "stamped": [{"seq": s_, "gen_time": g, "authority": a} for s_, g, a in sorted(stamped)],
            "errors": errors, "warnings": warnings}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Verifica un export de merma-expediente.")
    ap.add_argument("bundle")
    ap.add_argument("--blobs")
    ap.add_argument("--hmac-key-file")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        bundle = json.loads(Path(a.bundle).read_text("utf-8"))
        key = Path(a.hmac_key_file).read_bytes() if a.hmac_key_file else None
    except (OSError, ValueError) as exc:
        print(f"No pude leer la entrada: {exc}", file=sys.stderr)
        return 2
    blobs = Path(a.blobs) if a.blobs else None
    if blobs is None and (Path(a.bundle).parent / "blobs").is_dir():
        blobs = Path(a.bundle).parent / "blobs"
    r = verify(bundle, key, blobs)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print("VERIFICACIÓN: " + ("OK" if r["ok"] else "FALLÓ"))
        print(f"Entradas: {r['entries']}  Archivos comprobados: {r['blobs_checked']}  "
              f"Anclajes: {r['anchors']}")
        print(f"Head: {r['head']}")
        for e in r["errors"]:
            print(f"  ERROR  {e}")
        for w in r["warnings"]:
            print(f"  AVISO  {w}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
