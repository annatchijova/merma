# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from merma import access, web
from tests import fabrica

OWNER = "o" * 40


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = fabrica.store()
        access.approve_reader(cls.s, "duena", "lectora@ejemplo.invalid", "rol de prueba")
        cls.outbox = Path(tempfile.mkdtemp())
        app = web.App(cls.s, OWNER, access.OutboxMailer(cls.outbox), "http://127.0.0.1",
                      secure_cookie=False)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), web.make_handler(app))
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(r) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_duena_carga_y_reintento_no_duplica(self):
        h = {"Authorization": "Bearer " + OWNER}
        body = {**fabrica.viaje(), "client_event_id": "cola-0001-abcd"}
        self.assertEqual(self.req("POST", "/api/trips", body, h)[0], 201)
        st, raw, _ = self.req("POST", "/api/trips", body, h)
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["duplicate"])

    def test_registro_por_la_web(self):
        h = {"Authorization": "Bearer " + OWNER}
        self.assertEqual(self.req("POST", "/api/measure", {"radius_m": 500}, h)[0], 201)
        gasto = {"amount": "10.00", "currency": "ARS", "paid_by": "P", "concept": "Taxi ficticio",
                 "spent_at": "2026-01-15T09:30:00-03:00"}
        self.assertEqual(self.req("POST", "/api/expenses", gasto, h)[0], 201)
        self.assertEqual(self.req("POST", "/api/expenses", {**gasto, "amount": 10.5}, h)[0], 400)
        self.assertEqual(self.req("POST", "/api/missed", {"what": "x"})[0], 401)
        st, raw, _ = self.req("GET", "/api/registro", headers=h)
        self.assertEqual(json.loads(raw)["measure"]["radius_m"], 500)

    def test_sin_clave_no_escribe(self):
        self.assertEqual(self.req("POST", "/api/trips", fabrica.viaje())[0], 401)
        self.assertEqual(self.req("GET", "/api/trips")[0], 401)

    def test_flujo_lector(self):
        st, raw, _ = self.req("POST", "/api/login", {"email": "nadie@ejemplo.invalid"})
        st2, raw2, _ = self.req("POST", "/api/login", {"email": "lectora@ejemplo.invalid"})
        self.assertEqual((st, raw), (st2, raw2))  # misma respuesta: no revela quién está aprobado
        tok = next(self.outbox.iterdir()).read_text().split("auth?t=")[1].strip()
        st, _, hd = self.req("GET", "/auth?t=" + tok)
        self.assertEqual(st, 303)
        cookie = hd["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", hd["Set-Cookie"])
        self.assertEqual(self.req("GET", "/api/trips", headers={"Cookie": cookie})[0], 200)
        self.assertEqual(self.req("POST", "/api/trips", fabrica.viaje(), {"Cookie": cookie})[0], 401)
        st, raw, _ = self.req("GET", "/api/export/me", headers={"Cookie": cookie})
        ex = json.loads(raw)
        self.assertTrue(any(e["envelope"]["event_type"] == "read.logged" for e in ex["entries"]))
        self.assertEqual(self.req("GET", "/auth?t=" + tok)[0], 403)  # un solo uso
        self.assertTrue(self.s.verify().ok)

    def test_cabeceras_de_seguridad(self):
        st, _, hd = self.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("default-src 'self'", hd["Content-Security-Policy"])
        self.assertEqual(hd["Cache-Control"], "no-store")
        self.assertEqual(self.req("GET", "/static/../merma/web.py")[0], 404)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


if __name__ == "__main__":
    unittest.main()
