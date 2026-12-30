"""
Almacenamiento: SQLite append-only + archivos por contenido.

- La tabla `events` tiene triggers que ABORTAN cualquier UPDATE o DELETE.
  No es una defensa contra quien tiene el archivo (puede borrar el trigger):
  es un cinturón contra el error propio. La defensa real es la cadena
  (chain.py) y el anclaje externo (anchor.py).
- Una corrección nunca pisa: es un evento nuevo que apunta al anterior.
- Archivos (fotos, mails, PDF, audio) se guardan como blobs/aa/<sha256>,
  se abren con modo 'xb' (falla si ya existe) y quedan en sólo lectura.
  El original nunca se re-comprime ni se "normaliza".
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterator

from . import chain
from .canonical import canonical_json, now_ts

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY,
    prev_hash    TEXT NOT NULL,
    event_type   TEXT NOT NULL,
    actor        TEXT NOT NULL,
    received_at  TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    entry_hash   TEXT NOT NULL UNIQUE,
    entry_hmac   TEXT
);
CREATE TABLE IF NOT EXISTS client_ids (
    client_event_id TEXT PRIMARY KEY,
    seq             INTEGER NOT NULL REFERENCES events(seq)
);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events es append-only: las correcciones son eventos nuevos'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events es append-only: no se borra'); END;
CREATE TRIGGER IF NOT EXISTS client_ids_no_update BEFORE UPDATE ON client_ids
BEGIN SELECT RAISE(ABORT, 'client_ids es append-only'); END;
CREATE TRIGGER IF NOT EXISTS client_ids_no_delete BEFORE DELETE ON client_ids
BEGIN SELECT RAISE(ABORT, 'client_ids es append-only'); END;
"""


class DuplicateClientEvent(Exception):
    """El mismo evento ya llegó (reintento de la cola offline)."""

    def __init__(self, seq: int):
        super().__init__(f"Ya registrado en seq {seq}.")
        self.seq = seq


class Store:
    def __init__(self, root: str | os.PathLike, *, hmac_key: bytes | None = None,
                 clock=now_ts):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "blobs").mkdir(exist_ok=True)
        self.db_path = self.root / "ledger.sqlite3"
        self.key = hmac_key
        self.clock = clock
        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.db_path, check_same_thread=False,
                                  isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        try:
            self.db.close()
        except Exception:
            pass

    def __del__(self):
        self.close()

    # ---------- registro ----------

    @property
    def ledger_id(self) -> str | None:
        row = self.db.execute("SELECT v FROM meta WHERE k='ledger_id'").fetchone()
        return row[0] if row else None

    def open_ledger(self, ledger_id: str, owner: str, note: str = "") -> chain.Entry:
        if self.ledger_id is not None:
            raise RuntimeError("El registro ya está abierto.")
        self.db.execute("INSERT INTO meta(k, v) VALUES ('ledger_id', ?)", (ledger_id,))
        return self.append("ledger.opened", owner, {
            "schema_version": chain.SCHEMA_VERSION,
            "owner": owner,
            "hmac_mode": "hash+hmac" if self.key else "solo-hash",
            "note": note,
        })

    def head(self) -> tuple[int, str]:
        row = self.db.execute(
            "SELECT seq, entry_hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        if row is None:
            return -1, chain.genesis_hash(self.ledger_id)
        return row[0], row[1]

    def append(self, event_type: str, actor: str, payload: dict[str, Any], *,
               client_event_id: str | None = None) -> chain.Entry:
        if self.ledger_id is None:
            raise RuntimeError("Abrí el registro primero (open_ledger).")
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if client_event_id is not None:
                    row = self.db.execute(
                        "SELECT seq FROM client_ids WHERE client_event_id=?",
                        (client_event_id,)).fetchone()
                    if row:
                        raise DuplicateClientEvent(row[0])
                last_seq, prev = self.head()
                received_at = self.clock()
                # El reloj del servidor nunca va para atrás en la cadena.
                last = self.db.execute(
                    "SELECT received_at FROM events ORDER BY seq DESC LIMIT 1").fetchone()
                if last and received_at < last[0]:
                    received_at = last[0]
                e = chain.build_entry(ledger_id=self.ledger_id, seq=last_seq + 1,
                                      prev_hash=prev, event_type=event_type, actor=actor,
                                      received_at=received_at, payload=payload,
                                      key=self.key)
                self.db.execute(
                    "INSERT INTO events(seq, prev_hash, event_type, actor, received_at,"
                    " payload_json, entry_hash, entry_hmac) VALUES (?,?,?,?,?,?,?,?)",
                    (e.seq, e.prev_hash, e.event_type, e.actor, e.received_at,
                     canonical_json(e.payload), e.entry_hash, e.entry_hmac))
                if client_event_id is not None:
                    self.db.execute("INSERT INTO client_ids VALUES (?, ?)",
                                    (client_event_id, e.seq))
                self.db.execute("COMMIT")
                return e
            except BaseException:
                self.db.execute("ROLLBACK")
                raise

    # ---------- lectura ----------

    def entries(self, event_types: tuple[str, ...] | None = None) -> Iterator[chain.Entry]:
        sql = ("SELECT seq, prev_hash, event_type, actor, received_at, payload_json,"
               " entry_hash, entry_hmac FROM events")
        args: tuple = ()
        if event_types:
            sql += " WHERE event_type IN (%s)" % ",".join("?" * len(event_types))
            args = event_types
        for r in self.db.execute(sql + " ORDER BY seq", args):
            yield chain.Entry(r[0], r[1], r[2], r[3], r[4], json.loads(r[5]), r[6], r[7])

    def by_hash(self, h: str) -> chain.Entry | None:
        for e in self.entries():
            if e.entry_hash == h:
                return e
        return None

    def export_entries(self) -> list[dict[str, Any]]:
        lid = self.ledger_id
        return [e.as_dict(lid) for e in self.entries()]

    def verify(self) -> chain.Verification:
        return chain.verify_entries(self.ledger_id, self.export_entries(), self.key)

    # ---------- blobs ----------

    def blob_path(self, sha256: str) -> Path:
        if not chain.is_hex64(sha256):
            raise ValueError("sha256 inválido.")
        return self.root / "blobs" / sha256[:2] / sha256

    def put_blob(self, data: bytes) -> str:
        """Guarda bytes tal cual. Devuelve el SHA-256. Nunca sobrescribe."""
        h = hashlib.sha256(data).hexdigest()
        p = self.blob_path(h)
        p.parent.mkdir(exist_ok=True)
        try:
            with open(p, "xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(p, 0o444)
        except FileExistsError:
            if hashlib.sha256(p.read_bytes()).hexdigest() != h:
                raise RuntimeError(f"El blob {h} en disco no coincide con su nombre: "
                                   "alguien lo modificó.")
        return h

    def get_blob(self, sha256: str) -> bytes:
        data = self.blob_path(sha256).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha256:
            raise RuntimeError(f"Blob {sha256} alterado en disco.")
        return data

    def has_blob(self, sha256: str) -> bool:
        return self.blob_path(sha256).exists()
