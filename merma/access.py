"""
Acceso de lectores aprobados por mail, con link de un solo uso.

- Sólo la dueña escribe. Un lector aprobado sólo lee.
- El token viaja una vez por mail. En la cadena queda sólo su SHA-256,
  la expiración y, al usarse, token.redeemed. Un token usado o vencido
  no abre nada.
- Pedir un link nunca revela si un mail está aprobado: la respuesta es la
  misma, y el tiempo también. Sin el piso de tiempo constante la diferencia
  medida era de 124x (0,012 ms contra 1,5 ms), suficiente para enumerar por
  cronometraje quiénes intervienen en el caso.
- Un link nuevo invalida el anterior del mismo mail: nunca hay dos vivos.
- Cada lectura y cada exportación quedan en la cadena (read.logged,
  export.made): quién leyó qué y cuándo es parte del registro.
- Un lector exporta en JSON lo que ÉL hizo (sus lecturas y exportaciones),
  con el hash y el sobre de cada entrada para verificarlo.

El envío del mail está detrás de un adaptador. El de este esqueleto
(OutboxMailer) escribe el link en una carpeta local: no sale nada a la red.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from .canonical import format_ts, parse_ts
from .store import Store

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
TOKEN_TTL = timedelta(minutes=15)
# Piso de tiempo para /api/link. El camino aprobado hace trabajo real (token,
# escritura en la cadena, envío); el no aprobado vuelve enseguida. Sin un piso
# común, el reloj dice lo que la respuesta calla.
LINK_FLOOR_S = 0.05


def norm_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL.match(email):
        raise ValueError("Mail inválido.")
    return email


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def approved_readers(store: Store) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for e in store.entries(("reader.approved", "reader.revoked")):
        if e.event_type == "reader.approved":
            out[e.payload["email"]] = {"role": e.payload["role"], "since_seq": e.seq}
        else:
            out.pop(e.payload["email"], None)
    return out


def approve_reader(store: Store, owner: str, email: str, role: str):
    role = (role or "").strip()
    if not role or len(role) > 80:
        raise ValueError("Rol del lector: texto corto obligatorio (ej. juzgado).")
    return store.append("reader.approved", owner, {"email": norm_email(email), "role": role})


def revoke_reader(store: Store, owner: str, email: str, reason: str):
    return store.append("reader.revoked", owner, {"email": norm_email(email), "reason": reason})


class Mailer(Protocol):
    def send_login_link(self, email: str, link: str) -> None: ...


class OutboxMailer:
    """No manda nada: deja el link en outbox/ para probar el flujo."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def send_login_link(self, email: str, link: str) -> None:
        name = hashlib.sha256(email.encode()).hexdigest()[:12]
        (self.folder / f"{name}-{secrets.token_hex(4)}.txt").write_text(
            f"Para: {email}\nLink de acceso (un solo uso, {int(TOKEN_TTL.total_seconds() // 60)} min):\n{link}\n",
            "utf-8")


def request_link(store: Store, owner: str, email: str, mailer: Mailer, base_url: str,
                 now: datetime | None = None, floor_s: float = LINK_FLOOR_S) -> None:
    """Siempre termina igual hacia afuera: misma respuesta y mismo tiempo.

    Sólo emite token si el mail está aprobado. El piso de tiempo se aplica a
    los dos caminos; sin él, el aprobado tarda dos órdenes de magnitud más y
    la lista de lectores se enumera cronometrando.
    """
    started = time.perf_counter()
    try:
        _issue_link(store, owner, email, mailer, base_url, now)
    finally:
        remaining = floor_s - (time.perf_counter() - started)
        if remaining > 0:
            time.sleep(remaining)


def _issue_link(store: Store, owner: str, email: str, mailer: Mailer, base_url: str,
                now: datetime | None) -> None:
    try:
        email = norm_email(email)
    except ValueError:
        return
    if email not in approved_readers(store):
        return
    now = now or datetime.now(timezone.utc)
    token = secrets.token_urlsafe(32)
    store.append("token.issued", owner, {
        "email": email, "token_sha256": token_hash(token),
        "expires_at": format_ts(now + TOKEN_TTL)})
    mailer.send_login_link(email, f"{base_url.rstrip('/')}/auth?t={token}")


def redeem(store: Store, token: str, now: datetime | None = None) -> str:
    """Devuelve el mail del lector o levanta PermissionError. Un solo uso."""
    now = now or datetime.now(timezone.utc)
    th = token_hash(token or "")
    issued = None
    latest_for_email: dict[str, int] = {}
    for e in store.entries(("token.issued", "token.redeemed")):
        if e.event_type == "token.issued":
            latest_for_email[e.payload["email"]] = e.seq
            if hmac.compare_digest(e.payload["token_sha256"], th):
                issued = e
        elif e.event_type == "token.redeemed" and e.payload["token_sha256"] == th:
            raise PermissionError("Ese link ya se usó.")
    if issued is None:
        raise PermissionError("Link inválido.")
    # Un link nuevo invalida el anterior: nunca hay dos vivos para un mismo
    # mail, así pedir el link diez veces no deja diez puertas abiertas.
    if latest_for_email.get(issued.payload["email"]) != issued.seq:
        raise PermissionError("Se pidió un link más nuevo; ése quedó sin efecto.")
    if now > parse_ts(issued.payload["expires_at"], "expires_at"):
        raise PermissionError("Ese link venció.")
    email = issued.payload["email"]
    if email not in approved_readers(store):
        raise PermissionError("Acceso revocado.")
    store.append("token.redeemed", email, {"email": email, "token_sha256": th,
                                           "issued_seq": issued.seq})
    return email


def log_read(store: Store, email: str, what: str, detail: dict[str, Any] | None = None):
    return store.append("read.logged", email, {"email": email, "what": what,
                                               "detail": detail or {}})


def reader_export(store: Store, email: str) -> dict[str, Any]:
    """Lo que hizo este lector, con sobre y hash de cada entrada."""
    store.append("export.made", email, {"email": email, "scope": "propio"})
    lid = store.ledger_id
    mine = [e.as_dict(lid) for e in store.entries()
            if e.actor == email or (e.event_type in ("token.issued", "reader.approved",
                                                     "reader.revoked")
                                    and e.payload.get("email") == email)]
    head_seq, head_hash = store.head()
    return {"format": "merma-expediente/export-lector/1", "ledger_id": lid,
            "reader": email, "head": {"seq": head_seq, "entry_hash": head_hash},
            "entries": mine,
            "how_to_verify": ("Cada entrada se verifica recalculando SHA-256 sobre el "
                              "JSON canónico del sobre. Para ubicarla en la cadena completa "
                              "pedí el export completo y corré verificar.py.")}
