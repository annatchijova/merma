# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import copy
import sqlite3
import unittest

from merma import chain
from merma.canonical import canonical_json
from tests import fabrica


class Cadena(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        for i in range(3):
            self.s.append("read.logged", "lector@ejemplo.invalid",
                          {"email": "lector@ejemplo.invalid", "what": f"cosa {i}", "detail": {}})

    def test_verifica_limpia(self):
        v = self.s.verify()
        self.assertTrue(v.ok, v.errors)
        self.assertEqual(v.entries, 4)
        self.assertTrue(v.hmac_checked)

    def test_float_prohibido(self):
        with self.assertRaises(TypeError):
            canonical_json({"x": 1.5})
        with self.assertRaises(TypeError):
            self.s.append("read.logged", "x", {"email": "x", "what": 0.1, "detail": {}})

    def test_negativa_edicion_en_export(self):
        e = self.s.export_entries()
        e[2]["envelope"]["payload"]["what"] = "otra cosa"
        v = chain.verify_entries("ledger-prueba", e, fabrica.KEY)
        self.assertFalse(v.ok)
        self.assertTrue(any("edición detectada" in x for x in v.errors), v.errors)

    def test_negativa_edicion_en_la_base(self):
        db = sqlite3.connect(self.s.db_path)
        db.execute("DROP TRIGGER events_no_update")
        db.execute("UPDATE events SET payload_json = ? WHERE seq = 2",
                   ('{"detail":{},"email":"lector@ejemplo.invalid","what":"editado"}',))
        db.commit()
        db.close()
        v = self.s.verify()
        self.assertFalse(v.ok)
        self.assertTrue(any("seq 2" in x and "edición" in x for x in v.errors), v.errors)

    def test_triggers_impiden_editar_y_borrar(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.db.execute("UPDATE events SET actor='otro' WHERE seq=1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.db.execute("DELETE FROM events WHERE seq=3")

    def test_recalcular_toda_la_cadena_sin_clave(self):
        """Límite honesto: sin clave, recalcular todo pasa. Con clave, no."""
        e = self.s.export_entries()
        prev = chain.genesis_hash("ledger-prueba")
        for item in e:
            env = item["envelope"]
            if env["seq"] == 2:
                env["payload"]["what"] = "reescrito"
            env["prev_hash"] = prev
            item["entry_hash"] = chain.entry_hash(env)
            prev = item["entry_hash"]
        self.assertTrue(chain.verify_entries("ledger-prueba", e, None).ok)
        v = chain.verify_entries("ledger-prueba", e, fabrica.KEY)
        self.assertFalse(v.ok)
        self.assertTrue(any("HMAC" in x for x in v.errors))

    def test_borrar_o_reordenar_se_detecta(self):
        e = self.s.export_entries()
        del e[2]
        self.assertFalse(chain.verify_entries("ledger-prueba", e, fabrica.KEY).ok)
        e = self.s.export_entries()
        e[1], e[2] = e[2], e[1]
        self.assertFalse(chain.verify_entries("ledger-prueba", e, fabrica.KEY).ok)

    def test_injerto_en_otro_registro(self):
        v = chain.verify_entries("otro-ledger", self.s.export_entries(), fabrica.KEY)
        self.assertFalse(v.ok)

    def test_reloj_del_servidor_no_retrocede(self):
        r = fabrica.Reloj()
        s = fabrica.store(clock=r)
        r.t = r.t.replace(year=2025)  # el reloj del servidor salta para atrás
        s.append("read.logged", "x", {"email": "x", "what": "y", "detail": {}})
        self.assertTrue(s.verify().ok)

    def test_tipo_desconocido(self):
        with self.assertRaises(ValueError):
            self.s.append("cosa.inventada", "x", {})
        with self.assertRaises(ValueError):
            self.s.append("ledger.opened", "x", {})


if __name__ == "__main__":
    unittest.main()
