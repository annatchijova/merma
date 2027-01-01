"""
Pruebas del anclaje temporal: lo que convierte "nadie editó esto" en
"esto ya existía tal día".

El nonce y el messageImprint se comprueban porque sin eso un token viejo, o
un sello de otro digest, pasaban: el módulo los pedía y no los miraba.

Nada acá sale a la red. El parser se validó aparte contra cuatro TSA reales
(DigiCert, Sectigo, FreeTSA, Bélgica) y contra `openssl ts -reply -text`, que
lee el mismo digest; eso no se automatiza en la suite para no depender de
internet ni de terceros.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from merma import anchor
from merma.export import export_bundle
from tests import fabrica

import verificar


class LecturaDelToken(unittest.TestCase):
    def setUp(self):
        self.d = hashlib.sha256(b"contenido de prueba").digest()
        self.tok = fabrica.tsr_falso(self.d, nonce=4242)

    def test_lee_digest_genTime_y_nonce(self):
        i = anchor.parse_tstinfo(self.tok)
        self.assertEqual(i["message_imprint"], self.d.hex())
        self.assertEqual(i["gen_time"], "20261230142940Z")
        self.assertEqual(i["nonce"], 4242)

    def test_un_nonce_distinto_se_rechaza(self):
        """Sin esto el nonce es decorativo y una respuesta repetida pasa."""
        with self.assertRaises(ValueError):
            anchor.check_token(self.tok, digest_hex=self.d.hex(), nonce=4243)

    def test_un_sello_de_otro_digest_se_rechaza(self):
        otro = hashlib.sha256(b"otra cosa").hexdigest()
        with self.assertRaises(ValueError):
            anchor.check_token(self.tok, digest_hex=otro, nonce=4242)

    def test_la_app_y_el_verificador_leen_lo_mismo(self):
        """Dos copias del parser; si divergen, la verificación no vale."""
        mia = anchor.parse_tstinfo(self.tok)
        suya = verificar.read_token(self.tok)
        self.assertEqual(mia["message_imprint"], suya["digest"])
        self.assertEqual(mia["gen_time"], suya["gen_time"])
        self.assertEqual(mia["nonce"], suya["nonce"])
        self.assertTrue(suya["sha256"])


class RegistroDelAnclaje(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_guarda_la_hora_rotulada_como_dicha_por_la_tsa(self):
        seq, h = self.s.head()
        e = anchor.record_anchor(self.s, "duena", method="rfc3161", anchored_seq=seq,
                                 anchored_hash=h, nonce=7,
                                 token=fabrica.tsr_falso(bytes.fromhex(h), nonce=7),
                                 authority="tsa-de-prueba")
        self.assertEqual(e.payload["gen_time_declarado_por_la_tsa"], "20261230142940Z")
        # La firma no se valida acá y el registro lo dice, no lo insinúa.
        self.assertFalse(e.payload["firma_validada_aqui"])

    def test_token_con_nonce_ajeno_no_se_registra(self):
        seq, h = self.s.head()
        with self.assertRaises(ValueError):
            anchor.record_anchor(self.s, "duena", method="rfc3161", anchored_seq=seq,
                                 anchored_hash=h, nonce=7,
                                 token=fabrica.tsr_falso(bytes.fromhex(h), nonce=8),
                                 authority="x")


class AnclajeDiario(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def _sella(self, store, owner, url):
        seq, h = store.head()
        return anchor.record_anchor(store, owner, method="rfc3161", anchored_seq=seq,
                                    anchored_hash=h, nonce=7, authority=url,
                                    token=fabrica.tsr_falso(bytes.fromhex(h), nonce=7))

    def _caida(self, store, owner, url):
        if url == "caida":
            raise OSError("sin respuesta")
        return self._sella(store, owner, url)

    def test_sin_novedades_no_agrega_nada(self):
        self.assertIsNotNone(anchor.anchor_daily(self.s, "duena", ("a",), self._sella))
        antes = self.s.head()
        self.assertIsNone(anchor.anchor_daily(self.s, "duena", ("a",), self._sella))
        self.assertEqual(self.s.head(), antes)

    def test_si_una_tsa_no_responde_usa_la_siguiente(self):
        e = anchor.anchor_daily(self.s, "duena", ("caida", "b"), self._caida)
        self.assertEqual(e.payload["authority"], "b")

    def test_si_ninguna_responde_falla_y_no_registra(self):
        antes = self.s.head()
        with self.assertRaises(RuntimeError):
            anchor.anchor_daily(self.s, "duena", ("caida",), self._caida)
        self.assertEqual(self.s.head(), antes)


class ElVerificadorInformaLaFecha(unittest.TestCase):
    def _paquete(self, store):
        out = Path(tempfile.mkdtemp(prefix="merma-anchor-")) / "paquete"
        export_bundle(store, "duena", out)
        return json.loads((out / "bundle.json").read_text("utf-8")), out

    def test_dice_desde_cuando_existe_el_hash(self):
        s = fabrica.store()
        seq, h = s.head()
        anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                             nonce=7, token=fabrica.tsr_falso(bytes.fromhex(h), nonce=7),
                             authority="tsa-de-prueba")
        bundle, out = self._paquete(s)
        r = verificar.verify(bundle, None, out / "blobs")
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual(r["stamped"][0]["gen_time"], "20261230142940Z")
        self.assertTrue(any("existia el 20261230142940Z" in w for w in r["warnings"]))

    def test_avisa_cuando_no_hay_anclaje(self):
        bundle, out = self._paquete(fabrica.store())
        r = verificar.verify(bundle, None, out / "blobs")
        self.assertEqual(r["stamped"], [])
        self.assertTrue(any("Sin anclajes externos" in w for w in r["warnings"]))

    def test_una_hora_declarada_que_no_es_la_del_token_falla(self):
        s = fabrica.store()
        seq, h = s.head()
        anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                             nonce=7, token=fabrica.tsr_falso(bytes.fromhex(h), nonce=7),
                             authority="tsa-de-prueba")
        bundle, out = self._paquete(s)
        for item in bundle["entries"]:
            if item["envelope"]["event_type"] == "anchor.recorded":
                item["envelope"]["payload"]["gen_time_declarado_por_la_tsa"] = "19990101000000Z"
        r = verificar.verify(bundle, None, out / "blobs")
        self.assertFalse(r["ok"])
        self.assertTrue(any("hora distinta" in e for e in r["errors"]), r["errors"])

    def test_un_nonce_registrado_que_no_es_el_del_token_falla(self):
        s = fabrica.store()
        seq, h = s.head()
        e = anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                                 nonce=7, token=fabrica.tsr_falso(bytes.fromhex(h), nonce=7),
                                 authority="x")
        # Una cadena internamente coherente, escrita por una app que no comprobó.
        s.append("anchor.recorded", "duena", {**e.payload, "nonce": "8"})
        bundle, out = self._paquete(s)
        r = verificar.verify(bundle, None, out / "blobs")
        self.assertEqual([x for x in r["errors"] if "nonce" not in x], [])
        self.assertEqual(len(r["errors"]), 1)


if __name__ == "__main__":
    unittest.main()
