"""
Web mínima (biblioteca estándar). Esqueleto: funciona en local, no es para
exponer a internet sin un proxy con TLS delante (ver docs/ARQUITECTURA.md).

Roles:
  dueña   Authorization: Bearer <MERMA_OWNER_TOKEN>. Escribe.
          (Stub: reemplazar por passkey/WebAuthn; ver docs.)
  lector  Link de un solo uso por mail -> cookie de sesión. Sólo lee.

Rutas:
  GET  /                      app de carga (cola offline en el navegador)
  GET  /lector                vista de lectura
  POST /api/login             {"email"} -> siempre la misma respuesta
  GET  /auth?t=TOKEN          canjea el link y abre sesión de lector
  GET  /api/trips             dueña o lector (el lector queda registrado)
  POST /api/trips             dueña; idempotente por client_event_id
  POST /api/trips/<hash>/correct   dueña; {"changes", "reason"}
  POST /api/trips/<hash>/retract   dueña; {"reason"}
  POST /api/blobs             dueña; cuerpo crudo, X-Filename, Content-Type, X-Role
  GET  /api/expediente        dueña o lector; índice en JSON
  GET  /api/registro          dueña o lector; medida, eventos perdidos, gastos
  POST /api/measure           dueña; {"radius_m", "center"?, "label"?, "ordered_on"?,
                              "valid_from"?, "valid_until"?}
  POST /api/missed            dueña; evento perdido; idempotente por client_event_id
  POST /api/expenses          dueña; gasto; idempotente por client_event_id
  POST /api/periods           dueña; parte negativo {"period_from", "period_to", "note"?}
  POST /api/backfill/open     dueña; {"period_from", "period_to", "sources", "reason"}
  POST /api/backfill/close    dueña
  POST /api/records/<hash>/correct|retract   dueña; {"changes"?, "reason"}
  GET  /api/export/me         lector; JSON de lo que hizo
  GET  /api/verify            dueña; verificación de la cadena

Correr:
  MERMA_OWNER_TOKEN=... MERMA_HMAC_KEY_FILE=clave.bin \\
      python3 -m merma.web --data datos/ --port 8080
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import secrets
import time
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import access, expediente, media, registro, trips
from .store import DuplicateClientEvent, Store

WEB = Path(__file__).resolve().parent.parent / "web"
MAX_BODY = 200 * 1024 * 1024  # grabaciones de video; streaming a disco: pendiente
SESSION_TTL = 8 * 3600
OWNER = "duena"

# /api/login es el único camino sin autenticar que escribe en la cadena
# (token.issued). En un registro append-only eso es irreversible: sin tope,
# un desconocido puede inflar el expediente con miles de entradas y degradarlo
# como prueba sin falsificar nada. El contador vive en memoria, nunca en la
# cadena, para no agregarle al problema que resuelve.
LOGIN_WINDOW_S = 600
LOGIN_MAX_PER_EMAIL = 3
LOGIN_MAX_PER_CLIENT = 10
LOGIN_MAX_BODY = 4096  # sin autenticar: lo que alcanza para un mail


def _client_id(data: dict) -> str | None:
    cid = data.pop("client_event_id", None)
    if cid is not None and not re.fullmatch(r"[A-Za-z0-9-]{8,64}", str(cid)):
        raise ValueError("client_event_id inválido.")
    return cid


class App:
    def __init__(self, store: Store, owner_token: str, mailer: access.Mailer,
                 base_url: str, secure_cookie: bool = True, trust_proxy: bool = False):
        self.store = store
        self.owner_token = owner_token
        self.mailer = mailer
        self.base_url = base_url
        self.secure_cookie = secure_cookie
        self.trust_proxy = trust_proxy
        # Sesiones: estado operativo, NO probatorio. Lo probatorio es token.redeemed.
        self.sessions: dict[str, tuple[str, float]] = {}
        self.login_hits: dict[str, list[float]] = {}

    def login_allowed(self, key: str, limit: int, now: float | None = None) -> bool:
        """Ventana deslizante en memoria. Decide ANTES de tocar la cadena."""
        now = now if now is not None else time.time()
        hits = [t for t in self.login_hits.get(key, []) if now - t < LOGIN_WINDOW_S]
        if len(hits) >= limit:
            self.login_hits[key] = hits
            return False
        hits.append(now)
        self.login_hits[key] = hits
        return True

    def client_of(self, forwarded: str | None, peer: str) -> str:
        """X-Forwarded-For lo escribe cualquiera: sólo cuenta si hay un proxy
        propio delante, y entonces vale el último valor, que es el que agregó él."""
        last = (forwarded or "").split(",")[-1].strip()
        return last if self.trust_proxy and last else peer

    def is_owner(self, auth_header: str | None) -> bool:
        if not auth_header or not auth_header.startswith("Bearer "):
            return False
        return hmac.compare_digest(auth_header[7:].encode(), self.owner_token.encode())

    def reader_of(self, cookie_header: str | None) -> str | None:
        if not cookie_header:
            return None
        c = SimpleCookie(cookie_header)
        sid = c.get("sid")
        if sid is None:
            return None
        hit = self.sessions.get(sid.value)
        if not hit or hit[1] < time.time():
            return None
        if hit[0] not in access.approved_readers(self.store):
            return None
        return hit[0]


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = "merma"
        sys_version = ""

        def log_message(self, fmt, *args):  # sin logs con datos personales en consola
            pass

        def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' blob: data:; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj) -> None:
            self._send(status, json.dumps(obj, ensure_ascii=False, indent=1).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _body(self, limit: int = MAX_BODY) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= limit:
                self.close_connection = True
                raise ValueError("Cuerpo demasiado grande.")
            return self.rfile.read(n)

        def _static(self, name: str):
            p = (WEB / name).resolve()
            if WEB not in p.parents or not p.is_file():
                return self._json(404, {"error": "no existe"})
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, p.read_bytes(), ctype)

        def do_GET(self):
            u = urlparse(self.path)
            owner = app.is_owner(self.headers.get("Authorization"))
            reader = app.reader_of(self.headers.get("Cookie"))
            try:
                if u.path == "/":
                    return self._static("index.html")
                if u.path == "/lector":
                    return self._static("lector.html")
                if re.fullmatch(r"/static/[a-z0-9_.-]+", u.path):
                    return self._static(u.path.rsplit("/", 1)[1])
                if u.path == "/sw.js":
                    return self._static("sw.js")
                if u.path == "/auth":
                    token = parse_qs(u.query).get("t", [""])[0]
                    email = access.redeem(app.store, token)
                    sid = secrets.token_urlsafe(32)
                    app.sessions[sid] = (email, time.time() + SESSION_TTL)
                    flags = "; HttpOnly; SameSite=Strict; Path=/"
                    if app.secure_cookie:
                        flags += "; Secure"
                    return self._send(303, b"", "text/plain",
                                      {"Location": "/lector", "Set-Cookie": f"sid={sid}{flags}"})
                if u.path == "/api/trips" and (owner or reader):
                    if reader:
                        access.log_read(app.store, reader, "trips")
                    return self._json(200, trips.current_trips(app.store))
                if u.path == "/api/expediente" and (owner or reader):
                    if reader:
                        access.log_read(app.store, reader, "expediente")
                    return self._json(200, expediente.build_index(app.store))
                if u.path == "/api/registro" and (owner or reader):
                    if reader:
                        access.log_read(app.store, reader, "registro")
                    return self._json(200, registro.current_records(app.store))
                if u.path == "/api/export/me" and reader:
                    return self._json(200, access.reader_export(app.store, reader))
                if u.path == "/api/verify" and owner:
                    v = app.store.verify()
                    return self._json(200, {"ok": v.ok, "entries": v.entries, "head": v.head_hash,
                                            "errors": v.errors, "warnings": v.warnings})
                return self._json(401 if u.path.startswith("/api/") else 404,
                                  {"error": "sin acceso"})
            except PermissionError as exc:
                return self._json(403, {"error": str(exc)})

        def do_POST(self):
            u = urlparse(self.path)
            owner = app.is_owner(self.headers.get("Authorization"))
            try:
                if u.path == "/api/login":
                    data = json.loads(self._body(LOGIN_MAX_BODY) or b"{}")
                    asked = str(data.get("email", ""))
                    # El tope se aplica al mail pedido y al cliente. La
                    # respuesta es la misma en los tres casos: conceder,
                    # ignorar por no aprobado, o frenar por tope. Un 429
                    # distinguible volvería a revelar qué mails existen.
                    client = app.client_of(self.headers.get("X-Forwarded-For"),
                                           self.client_address[0])
                    ok_email = app.login_allowed(f"m:{asked.strip().lower()}",
                                                 LOGIN_MAX_PER_EMAIL)
                    ok_client = app.login_allowed(f"c:{client}", LOGIN_MAX_PER_CLIENT)
                    if ok_email and ok_client:
                        access.request_link(app.store, OWNER, asked,
                                            app.mailer, app.base_url)
                    else:
                        time.sleep(access.LINK_FLOOR_S)
                    return self._json(202, {"ok": True, "msg": "Si el mail está aprobado, "
                                            "le llega un link de un solo uso."})
                if not owner:
                    return self._json(401, {"error": "sólo la dueña escribe"})
                if u.path == "/api/trips":
                    data = json.loads(self._body())
                    cid = _client_id(data)
                    e = trips.record_trip(app.store, OWNER, data, client_event_id=cid)
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash,
                                            "received_at": e.received_at})
                m = re.fullmatch(r"/api/trips/([0-9a-f]{64})/correct", u.path)
                if m:
                    data = json.loads(self._body())
                    e = trips.correct_trip(app.store, OWNER, m.group(1),
                                           data.get("changes") or {}, data.get("reason", ""))
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                m = re.fullmatch(r"/api/trips/([0-9a-f]{64})/retract", u.path)
                if m:
                    d = json.loads(self._body())
                    e = trips.retract_trip(app.store, OWNER, m.group(1), d.get("reason", ""))
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                if u.path == "/api/blobs":
                    e = media.attach_file(app.store, OWNER, self._body(),
                                          original_name=self.headers.get("X-Filename", "archivo"),
                                          media_type=self.headers.get("Content-Type",
                                                                      "application/octet-stream"),
                                          role=self.headers.get("X-Role", "foto_viaje"))
                    return self._json(201, {"seq": e.seq, "sha256": e.payload["sha256"]})
                if u.path == "/api/measure":
                    d = json.loads(self._body())
                    e = registro.configure_measure(app.store, OWNER,
                                                   radius_m=d.get("radius_m", registro.DEFAULT_RADIUS_M),
                                                   center=d.get("center"), label=d.get("label"),
                                                   ordered_on=d.get("ordered_on"),
                                                   valid_from=d.get("valid_from"),
                                                   valid_until=d.get("valid_until"))
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                if u.path in ("/api/missed", "/api/expenses"):
                    d = json.loads(self._body())
                    fn = registro.record_missed if u.path == "/api/missed" else registro.record_expense
                    cid = _client_id(d)
                    e = fn(app.store, OWNER, d, client_event_id=cid)
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                if u.path == "/api/periods":
                    d = json.loads(self._body())
                    e = registro.close_period(app.store, OWNER, period_from=d.get("period_from"),
                                              period_to=d.get("period_to"), note=d.get("note"))
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                if u.path == "/api/backfill/open":
                    d = json.loads(self._body())
                    e = registro.open_backfill(app.store, OWNER, period_from=d.get("period_from"),
                                               period_to=d.get("period_to"),
                                               sources=d.get("sources"), reason=d.get("reason"))
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                if u.path == "/api/backfill/close":
                    e = registro.close_backfill(app.store, OWNER)
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash,
                                            "entries": e.payload["entries"],
                                            "outside_period": e.payload["outside_period"]})
                m = re.fullmatch(r"/api/records/([0-9a-f]{64})/(correct|retract)", u.path)
                if m:
                    d = json.loads(self._body())
                    if m.group(2) == "correct":
                        e = registro.correct_record(app.store, OWNER, m.group(1),
                                                    d.get("changes") or {}, d.get("reason", ""))
                    else:
                        e = registro.retract_record(app.store, OWNER, m.group(1), d.get("reason", ""))
                    return self._json(201, {"seq": e.seq, "entry_hash": e.entry_hash})
                return self._json(404, {"error": "no existe"})
            except DuplicateClientEvent as dup:
                return self._json(200, {"seq": dup.seq, "duplicate": True})
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                return self._json(400, {"error": str(exc)})

    return H


def serve(data_dir: str, port: int, host: str = "127.0.0.1") -> None:
    owner_token = os.environ.get("MERMA_OWNER_TOKEN")
    if not owner_token or len(owner_token) < 32:
        raise SystemExit("Definí MERMA_OWNER_TOKEN (32+ caracteres).")
    key_file = os.environ.get("MERMA_HMAC_KEY_FILE")
    key = Path(key_file).read_bytes() if key_file else None
    store = Store(data_dir, hmac_key=key)
    if store.ledger_id is None:
        store.open_ledger(f"ledger-{secrets.token_hex(8)}", OWNER)
    base = os.environ.get("MERMA_BASE_URL", f"http://{host}:{port}")
    app = App(store, owner_token, access.OutboxMailer(Path(data_dir) / "outbox"), base,
              secure_cookie=base.startswith("https://"),
              trust_proxy=os.environ.get("MERMA_TRUST_PROXY") == "1")
    print(f"Escuchando en {base} (sólo local)")
    ThreadingHTTPServer((host, port), make_handler(app)).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    serve(a.data, a.port)
