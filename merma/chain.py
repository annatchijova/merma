"""
Núcleo de la cadena. Puro: sin disco, sin red, sin reloj propio.

Cada evento es un sobre:

    {ledger_id, seq, prev_hash, event_type, actor, received_at, payload}

    entry_hash = SHA-256(canonical_json(sobre))
    entry_hmac = HMAC-SHA256(clave, entry_hash)        (opcional)

- Génesis ligada al registro: prev_hash del seq 0 es
  SHA-256("merma-expediente/v1/genesis\\0" || ledger_id), así la historia
  de un registro no se puede presentar como la de otro.
- Sin clave, cualquiera verifica la cadena (sirve a un tercero).
- Con clave, el HMAC detecta a quien recalcule TODA la cadena después de
  editar algo: SHA-256 se puede recomputar, el HMAC no sin la clave.
  (Diseño dual tomado de continuum/legacy/core/hash_chain.py.)
- Lo que ninguno de los dos prueba: CUÁNDO existió la cadena. Eso lo da el
  anclaje externo (anchor.py). Ver docs/ARQUITECTURA.md, sección amenazas.

La verificación acumula TODOS los errores, no corta en el primero: quien
audita necesita el mapa completo del daño.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from typing import Any, Iterable

from .canonical import TS_PATTERN, canonical_bytes, canonical_json

SCHEMA_VERSION = "merma-expediente/1"
GENESIS_PREFIX = b"merma-expediente/v1/genesis\x00"

# Vocabulario cerrado. Un tipo nuevo es un cambio de esquema, no un string libre.
EVENT_TYPES = frozenset({
    "ledger.opened",
    # bitácora
    "trip.recorded", "trip.corrected", "trip.retracted",
    # archivos (fotos, adjuntos, documentos, derivados)
    "blob.attached",
    # expediente
    "doc.ingested", "citation.added", "citation.corrected", "transcript.attached",
    # acceso
    "reader.approved", "reader.revoked", "token.issued", "token.redeemed",
    "read.logged", "export.made",
    # anclaje externo
    "anchor.recorded",
    # registro propio: la medida, eventos perdidos y gastos (sólo carga manual)
    "measure.configured", "missed.recorded", "expense.recorded",
    # parte negativo y carga retrospectiva
    "period.closed", "backfill.opened", "backfill.closed",
    "record.corrected", "record.retracted",
})

OWNER_ONLY = frozenset({
    "ledger.opened", "trip.recorded", "trip.corrected", "trip.retracted",
    "blob.attached", "doc.ingested", "citation.added", "citation.corrected",
    "transcript.attached", "reader.approved", "reader.revoked", "token.issued",
    "anchor.recorded", "measure.configured", "missed.recorded", "expense.recorded",
    "period.closed", "backfill.opened", "backfill.closed",
    "record.corrected", "record.retracted",
})

HEX64 = frozenset("0123456789abcdef")


def is_hex64(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 64 and set(v) <= HEX64


def genesis_hash(ledger_id: str) -> str:
    if not ledger_id or not isinstance(ledger_id, str):
        raise ValueError("ledger_id vacío.")
    return hashlib.sha256(GENESIS_PREFIX + ledger_id.encode("utf-8")).hexdigest()


def envelope(*, ledger_id: str, seq: int, prev_hash: str, event_type: str,
             actor: str, received_at: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "ledger_id": ledger_id,
        "seq": seq,
        "prev_hash": prev_hash,
        "event_type": event_type,
        "actor": actor,
        "received_at": received_at,
        "payload": payload,
    }


def entry_hash(env: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_bytes(env)).hexdigest()


def entry_hmac(key: bytes | None, h: str) -> str | None:
    if key is None:
        return None
    return hmac.new(key, h.encode("ascii"), "sha256").hexdigest()


@dataclass(frozen=True)
class Entry:
    seq: int
    prev_hash: str
    event_type: str
    actor: str
    received_at: str
    payload: dict[str, Any]
    entry_hash: str
    entry_hmac: str | None

    def as_dict(self, ledger_id: str) -> dict[str, Any]:
        return {
            "envelope": envelope(ledger_id=ledger_id, seq=self.seq, prev_hash=self.prev_hash,
                                 event_type=self.event_type, actor=self.actor,
                                 received_at=self.received_at, payload=self.payload),
            "entry_hash": self.entry_hash,
            "entry_hmac": self.entry_hmac,
        }


def build_entry(*, ledger_id: str, seq: int, prev_hash: str, event_type: str,
                actor: str, received_at: str, payload: dict[str, Any],
                key: bytes | None) -> Entry:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"Tipo de evento desconocido: {event_type!r}.")
    if (seq == 0) != (event_type == "ledger.opened"):
        raise ValueError("ledger.opened va exactamente una vez y sólo en seq 0.")
    if not TS_PATTERN.match(received_at):
        raise ValueError("received_at fuera de la forma canónica UTC.")
    if not actor:
        raise ValueError("Todo evento tiene autor.")
    # Validar forma canónica ANTES de hashear (rechaza float, etc.).
    canonical_json(payload)
    env = envelope(ledger_id=ledger_id, seq=seq, prev_hash=prev_hash,
                   event_type=event_type, actor=actor, received_at=received_at,
                   payload=payload)
    h = entry_hash(env)
    return Entry(seq, prev_hash, event_type, actor, received_at, payload, h,
                 entry_hmac(key, h))


@dataclass
class Verification:
    ok: bool = True
    entries: int = 0
    head_hash: str | None = None
    hmac_checked: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def fail(self, msg: str) -> None:
        self.ok = False
        self.errors.append(msg)


def verify_entries(ledger_id: str, entries: Iterable[dict[str, Any]],
                   key: bytes | None = None) -> Verification:
    """
    Verifica una lista de entradas exportadas ({envelope, entry_hash, entry_hmac}).

    Comprueba: génesis ligada al ledger, seq denso desde 0, enlace prev→entry,
    recálculo del hash, HMAC si hay clave, vocabulario cerrado, received_at
    canónico y que el reloj del servidor nunca vaya para atrás.
    """
    v = Verification()
    expected_prev = genesis_hash(ledger_id)
    last_ts = None
    for i, item in enumerate(entries):
        v.entries += 1
        env = item.get("envelope") or {}
        where = f"seq {env.get('seq', '?')} (posición {i})"
        if env.get("ledger_id") != ledger_id:
            v.fail(f"{where}: pertenece a otro registro ({env.get('ledger_id')!r}).")
        if env.get("seq") != i:
            v.fail(f"{where}: seq no es denso; se esperaba {i}.")
        if env.get("prev_hash") != expected_prev:
            v.fail(f"{where}: prev_hash no enlaza con la entrada anterior.")
        et = env.get("event_type")
        if et not in EVENT_TYPES:
            v.fail(f"{where}: tipo de evento desconocido {et!r}.")
        if (i == 0) != (et == "ledger.opened"):
            v.fail(f"{where}: ledger.opened tiene que ser el seq 0 y sólo ése.")
        ts = env.get("received_at")
        if not isinstance(ts, str) or not TS_PATTERN.match(ts):
            v.fail(f"{where}: received_at no canónico.")
        else:
            if last_ts is not None and ts < last_ts:
                v.fail(f"{where}: el reloj del servidor retrocede ({ts} < {last_ts}).")
            last_ts = ts
        try:
            recomputed = entry_hash(env)
        except (TypeError, ValueError) as exc:
            v.fail(f"{where}: sobre sin forma canónica: {exc}")
            recomputed = None
        claimed = item.get("entry_hash")
        if recomputed is not None and recomputed != claimed:
            v.fail(f"{where}: el contenido no coincide con su hash (edición detectada).")
        if key is not None:
            v.hmac_checked = True
            want = entry_hmac(key, claimed or "")
            got = item.get("entry_hmac")
            if not got or not hmac.compare_digest(want, got):
                v.fail(f"{where}: HMAC inválido (cadena recalculada sin la clave, o clave equivocada).")
        expected_prev = claimed if is_hex64(claimed) else (recomputed or "")
    if v.entries == 0:
        v.fail("Cadena vacía.")
    v.head_hash = expected_prev if v.entries else None
    if key is None:
        v.warnings.append("Sin clave HMAC: se verificó integridad interna, no que la cadena "
                          "no haya sido recalculada entera.")
    return v
