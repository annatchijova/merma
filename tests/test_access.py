# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from merma import access
from tests import fabrica


class Acceso(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        self.out = Path(tempfile.mkdtemp())
        self.mailer = access.OutboxMailer(self.out)
        access.approve_reader(self.s, "duena", "Lectora@Ejemplo.invalid", "rol de prueba")

    def _token(self):
        files = sorted(self.out.iterdir(), key=lambda p: p.stat().st_mtime)
        return files[-1].read_text().split("auth?t=")[1].strip()

    def test_link_de_un_solo_uso(self):
        access.request_link(self.s, "duena", "lectora@ejemplo.invalid", self.mailer, "http://x")
        tok = self._token()
        self.assertEqual(access.redeem(self.s, tok), "lectora@ejemplo.invalid")
        with self.assertRaises(PermissionError):
            access.redeem(self.s, tok)
        for e in self.s.entries(("token.issued",)):
            self.assertNotIn(tok, str(e.payload))  # el token no queda en la cadena

    def test_no_aprobado_no_recibe_nada(self):
        access.request_link(self.s, "duena", "otra@ejemplo.invalid", self.mailer, "http://x")
        access.request_link(self.s, "duena", "no es un mail", self.mailer, "http://x")
        self.assertEqual(list(self.out.iterdir()), [])

    def test_vencido(self):
        access.request_link(self.s, "duena", "lectora@ejemplo.invalid", self.mailer, "http://x",
                            now=fabrica.T0 - timedelta(hours=1))
        with self.assertRaises(PermissionError):
            access.redeem(self.s, self._token(), now=fabrica.T0)

    def test_revocado(self):
        access.request_link(self.s, "duena", "lectora@ejemplo.invalid", self.mailer, "http://x")
        access.revoke_reader(self.s, "duena", "lectora@ejemplo.invalid", "fin de acceso")
        with self.assertRaises(PermissionError):
            access.redeem(self.s, self._token())

    def test_export_propio(self):
        access.approve_reader(self.s, "duena", "otro@ejemplo.invalid", "rol")
        access.log_read(self.s, "lectora@ejemplo.invalid", "trips")
        access.log_read(self.s, "otro@ejemplo.invalid", "trips")
        ex = access.reader_export(self.s, "lectora@ejemplo.invalid")
        actores = {e["envelope"]["actor"] for e in ex["entries"]}
        self.assertNotIn("otro@ejemplo.invalid", actores)
        self.assertTrue(any(e["envelope"]["event_type"] == "export.made" for e in ex["entries"]))
        self.assertTrue(self.s.verify().ok)


if __name__ == "__main__":
    unittest.main()
