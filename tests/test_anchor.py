# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import hashlib
import unittest

from merma import anchor
from tests import fabrica


class Anclaje(unittest.TestCase):
    def test_pedido_rfc3161_bien_formado(self):
        d = hashlib.sha256(b"x").digest()
        q = anchor.build_tsq(d, 12345)
        tag, s, e = anchor.read_tlv(q)
        self.assertEqual((tag, e), (0x30, len(q)))
        self.assertIn(anchor.SHA256_OID_DER, q)
        self.assertIn(d, q)
        self.assertTrue(q.endswith(b"\x01\x01\xff"))

    def test_registrar_anclaje(self):
        s = fabrica.store()
        seq, h = s.head()
        e = anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                                 token=fabrica.tsr_falso(bytes.fromhex(h)), authority="tsa-falsa")
        self.assertEqual(e.payload["anchored_hash"], h)
        self.assertTrue(s.verify().ok)

    def test_anclaje_que_no_coincide(self):
        s = fabrica.store()
        seq, h = s.head()
        with self.assertRaises(ValueError):
            anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash="0" * 64,
                                 token=b"", authority="x")
        with self.assertRaises(ValueError):
            anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                                 token=fabrica.tsr_falso(b"\x00" * 32), authority="x")

    def test_opentimestamps_pendiente(self):
        with self.assertRaises(NotImplementedError):
            anchor.OpenTimestampsAnchor().stamp(b"\x00" * 32)


if __name__ == "__main__":
    unittest.main()
