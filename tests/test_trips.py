# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import unittest

from merma import media, trips
from merma.store import DuplicateClientEvent
from tests import fabrica


class Viajes(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_tres_tiempos_separados(self):
        e = trips.record_trip(self.s, "duena", fabrica.viaje())
        p = e.payload
        self.assertEqual(p["declared_at"]["original"], "2026-01-15T08:59:00-03:00")
        self.assertEqual(p["declared_at"]["utc"], "2026-01-15T11:59:00.000000+00:00")
        self.assertEqual(p["device_captured_at"]["utc"], "2026-01-15T12:00:00.000000+00:00")
        self.assertNotEqual(e.received_at, p["device_captured_at"]["utc"])
        self.assertFalse(p["line_catalog"]["checked"])

    def test_carga_diferida_queda_a_la_vista(self):
        trips.record_trip(self.s, "duena",
                          fabrica.viaje(device_captured_at="2026-01-15T07:00:00-03:00",
                                        declared_at="2026-01-15T07:00:00-03:00"))
        t = trips.current_trips(self.s)[0]
        self.assertTrue(any("cola sin señal" in n for n in t["time_notes"]), t["time_notes"])

    def test_hora_sin_zona_se_rechaza(self):
        with self.assertRaises(ValueError):
            trips.record_trip(self.s, "duena", fabrica.viaje(declared_at="2026-01-15T08:59:00"))

    def test_medio_desconocido(self):
        with self.assertRaises(ValueError):
            trips.record_trip(self.s, "duena", fabrica.viaje(mode="teletransporte"))

    def test_correccion_no_pisa(self):
        e = trips.record_trip(self.s, "duena", fabrica.viaje())
        c = trips.correct_trip(self.s, "duena", e.entry_hash, {"internal_number": "1111"},
                               "me equivoqué de interno")
        trips.correct_trip(self.s, "duena", c.entry_hash, {"destination": "Otro Destino"}, "precisión")
        t = trips.current_trips(self.s)[0]
        self.assertEqual(t["current"]["internal_number"], "1111")
        self.assertEqual(t["current"]["destination"], "Otro Destino")
        self.assertEqual(len(t["history"]), 3)
        original = self.s.by_hash(e.entry_hash)
        self.assertEqual(original.payload["internal_number"], "0000")
        self.assertTrue(self.s.verify().ok)

    def test_correccion_exige_motivo_y_destino_valido(self):
        e = trips.record_trip(self.s, "duena", fabrica.viaje())
        with self.assertRaises(ValueError):
            trips.correct_trip(self.s, "duena", e.entry_hash, {"line": "1"}, "")
        with self.assertRaises(ValueError):
            trips.correct_trip(self.s, "duena", "0" * 64, {"line": "1"}, "x")

    def test_retiro(self):
        e = trips.record_trip(self.s, "duena", fabrica.viaje())
        trips.retract_trip(self.s, "duena", e.entry_hash, "cargado dos veces")
        self.assertEqual(trips.current_trips(self.s)[0]["retracted"]["reason"], "cargado dos veces")

    def test_cola_offline_idempotente(self):
        trips.record_trip(self.s, "duena", fabrica.viaje(), client_event_id="abc-12345")
        with self.assertRaises(DuplicateClientEvent):
            trips.record_trip(self.s, "duena", fabrica.viaje(), client_event_id="abc-12345")
        self.assertEqual(len(trips.current_trips(self.s)), 1)

    def test_foto_tiene_que_estar_adjunta(self):
        with self.assertRaises(ValueError):
            trips.record_trip(self.s, "duena", fabrica.viaje(photo_sha256="a" * 64))
        b = media.attach_file(self.s, "duena", fabrica.jpeg_con_exif(),
                              original_name="foto.jpg", media_type="image/jpeg")
        e = trips.record_trip(self.s, "duena", fabrica.viaje(photo_sha256=b.payload["sha256"]))
        self.assertEqual(e.payload["photo_sha256"], b.payload["sha256"])


if __name__ == "__main__":
    unittest.main()
