"""
Pruebas del endurecimiento del acceso por link.

La lista blanca ya existía y funcionaba. Lo que se prueba acá es que cumpla
lo que el módulo promete: que no se pueda averiguar quién está aprobado, que
pedir el link diez veces no deje diez puertas abiertas, y que nadie sin
autenticar pueda inflar una cadena append-only.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import http.client
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from merma import access, web
from tests import fabrica

APROBADO = "juzgado@ejemplo.test"
DESCONOCIDO = "nadie@ejemplo.test"


def _mailer():
    return access.OutboxMailer(tempfile.mkdtemp(prefix="merma-outbox-"))


class NoSeFiltraQuienEstaAprobado(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        access.approve_reader(self.s, "duena", APROBADO, "juzgado")
        self.m = _mailer()

    def _medir(self, email, vueltas=8):
        peor = 0.0
        for _ in range(vueltas):
            a = time.perf_counter()
            access.request_link(self.s, "duena", email, self.m, "http://x")
            peor = max(peor, time.perf_counter() - a)
        return peor

    def test_el_tiempo_no_distingue_un_mail_aprobado_de_uno_que_no(self):
        """Sin el piso la diferencia medida era de 124x."""
        desconocido = self._medir(DESCONOCIDO)
        aprobado = self._medir(APROBADO)
        self.assertGreaterEqual(desconocido, access.LINK_FLOOR_S * 0.9)
        # Ambos caminos quedan dentro del mismo orden de magnitud.
        self.assertLess(max(aprobado, desconocido) / min(aprobado, desconocido), 2.0,
                        f"aprobado {aprobado:.4f}s vs desconocido {desconocido:.4f}s")

    def test_un_mail_no_aprobado_nunca_emite_token(self):
        access.request_link(self.s, "duena", DESCONOCIDO, self.m, "http://x")
        self.assertEqual(sum(1 for _ in self.s.entries(("token.issued",))), 0)


class UnLinkNuevoInvalidaElAnterior(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        access.approve_reader(self.s, "duena", APROBADO, "juzgado")
        self.m = _mailer()

    def _ultimo_token(self):
        carpeta = self.m.folder
        archivos = sorted(carpeta.iterdir(), key=lambda p: p.stat().st_mtime)
        return archivos[-1].read_text("utf-8").rsplit("t=", 1)[1].strip()

    def test_el_viejo_deja_de_servir(self):
        access.request_link(self.s, "duena", APROBADO, self.m, "http://x")
        viejo = self._ultimo_token()
        access.request_link(self.s, "duena", APROBADO, self.m, "http://x")
        nuevo = self._ultimo_token()
        self.assertNotEqual(viejo, nuevo)
        with self.assertRaises(PermissionError):
            access.redeem(self.s, viejo)
        self.assertEqual(access.redeem(self.s, nuevo), APROBADO)

    def test_el_nuevo_no_se_puede_usar_dos_veces(self):
        access.request_link(self.s, "duena", APROBADO, self.m, "http://x")
        t = self._ultimo_token()
        access.redeem(self.s, t)
        with self.assertRaises(PermissionError):
            access.redeem(self.s, t)


class TopeDePedidos(unittest.TestCase):
    """Sin tope, un desconocido infla una cadena que no se puede podar."""

    def setUp(self):
        self.app = web.App(fabrica.store(), "token-duena", _mailer(), "http://x")

    def test_frena_por_mail(self):
        permitidos = sum(1 for _ in range(10)
                         if self.app.login_allowed(f"m:{APROBADO}", web.LOGIN_MAX_PER_EMAIL))
        self.assertEqual(permitidos, web.LOGIN_MAX_PER_EMAIL)

    def test_frena_por_cliente(self):
        permitidos = sum(1 for _ in range(30)
                         if self.app.login_allowed("c:203.0.113.9", web.LOGIN_MAX_PER_CLIENT))
        self.assertEqual(permitidos, web.LOGIN_MAX_PER_CLIENT)

    def test_la_ventana_se_corre(self):
        ahora = time.time()
        for _ in range(web.LOGIN_MAX_PER_EMAIL):
            self.app.login_allowed("m:x", web.LOGIN_MAX_PER_EMAIL, now=ahora)
        self.assertFalse(self.app.login_allowed("m:x", web.LOGIN_MAX_PER_EMAIL, now=ahora))
        futuro = ahora + web.LOGIN_WINDOW_S + 1
        self.assertTrue(self.app.login_allowed("m:x", web.LOGIN_MAX_PER_EMAIL, now=futuro))

    def test_claves_distintas_no_se_pisan(self):
        for _ in range(web.LOGIN_MAX_PER_EMAIL):
            self.app.login_allowed("m:uno", web.LOGIN_MAX_PER_EMAIL)
        self.assertTrue(self.app.login_allowed("m:dos", web.LOGIN_MAX_PER_EMAIL))

    def test_un_encabezado_inventado_no_evade_el_tope(self):
        self.assertEqual(self.app.client_of("198.51.100.1, 198.51.100.2", "127.0.0.1"), "127.0.0.1")
        self.app.trust_proxy = True
        self.assertEqual(self.app.client_of("inventado, 198.51.100.2", "127.0.0.1"), "198.51.100.2")
        self.assertEqual(self.app.client_of(None, "127.0.0.1"), "127.0.0.1")

    def test_el_tope_no_toca_la_cadena(self):
        antes = self.app.store.head()[0]
        for _ in range(50):
            self.app.login_allowed("c:203.0.113.9", web.LOGIN_MAX_PER_CLIENT)
        self.assertEqual(self.app.store.head()[0], antes)


class CuerpoSinAutenticar(unittest.TestCase):
    """El pedido de link no exige clave: no puede aceptar cuerpos enormes."""

    def setUp(self):
        app = web.App(fabrica.store(), "token-duena", _mailer(), "http://x")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), web.make_handler(app))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def _declara(self, largo):
        c = http.client.HTTPConnection(*self.srv.server_address, timeout=5)
        self.addCleanup(c.close)
        c.putrequest("POST", "/api/login")
        c.putheader("Content-Length", str(largo))
        c.endheaders()
        return c.getresponse().status  # responde sin esperar el cuerpo

    def test_rechaza_por_el_largo_declarado_sin_leerlo(self):
        self.assertEqual(self._declara(web.LOGIN_MAX_BODY + 1), 400)

    def test_un_largo_negativo_no_deja_el_hilo_leyendo(self):
        self.assertEqual(self._declara(-1), 400)


if __name__ == "__main__":
    unittest.main()
