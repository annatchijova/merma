# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import unittest

from merma import geo, media, registro, trips
from tests import fabrica

DECLARADO = {"label": "Lugar ficticio", "lat": "-10.000000", "lon": "-20.000000"}
CENTRO = {"lat": "-10.000000", "lon": "-20.010000"}  # ficticio, en el océano


class Ubicacion(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_coordenadas_como_texto(self):
        with self.assertRaises(ValueError):
            geo.point({"lat": -10.0, "lon": "-20.0"}, "x")  # float rechazado
        with self.assertRaises(ValueError):
            geo.point({"lat": "-95.0", "lon": "-20.0"}, "x")

    def test_dispositivo_crudo_no_verificado(self):
        e = trips.record_trip(self.s, "duena", fabrica.viaje(
            declared_location=DECLARADO,
            device_location_raw={"source": "navegador", "lat": "-10.050000", "lon": "-20.000000",
                                 "accuracy_m": 30}))
        self.assertFalse(e.payload["device_location_raw"]["verified"])
        notas = trips.current_trips(self.s)[0]["location_notes"]
        self.assertTrue(any(n.startswith("DISCREPANCIA") and "dispositivo" in n for n in notas), notas)

    def test_exif_gps_equivocado_se_muestra_como_discrepancia(self):
        foto = media.attach_file(self.s, "duena", fabrica.jpeg_con_gps(), original_name="f.jpg",
                                 media_type="image/jpeg")
        side = json.loads(self.s.get_blob(foto.payload["exif_sidecar_sha256"]))
        self.assertTrue(side["gps_present"])
        self.assertEqual(geo.exif_gps_to_point(side["fields"]["GPS"]),
                         {"lat": "-10.050000", "lon": "-20.000000"})
        trips.record_trip(self.s, "duena", fabrica.viaje(declared_location=DECLARADO,
                                                         photo_sha256=foto.payload["sha256"]))
        notas = trips.current_trips(self.s)[0]["location_notes"]
        self.assertTrue(any("EXIF" in n and "DISCREPANCIA" in n for n in notas), notas)

    def test_medida_sobre_lo_declarado_nunca_sobre_el_dispositivo(self):
        registro.configure_measure(self.s, "duena", center=CENTRO)
        trips.record_trip(self.s, "duena", fabrica.viaje(
            device_location_raw={"source": "navegador", "lat": "-10.000000", "lon": "-20.010000"}))
        notas = trips.current_trips(self.s)[0]["location_notes"]
        self.assertFalse(any("centro de la medida" in n for n in notas), notas)
        trips.record_trip(self.s, "duena", fabrica.viaje(declared_location=DECLARADO))
        notas = trips.current_trips(self.s)[1]["location_notes"]
        self.assertTrue(any("DECLARADA" in n and "radio 500 m" in n for n in notas), notas)


class Registro(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_medida_por_defecto_y_cambios_quedan(self):
        registro.configure_measure(self.s, "duena")
        registro.configure_measure(self.s, "duena", radius_m=700, label="cambio ficticio")
        self.assertEqual(registro.current_measure(self.s)["radius_m"], 700)
        self.assertEqual(sum(1 for _ in self.s.entries(("measure.configured",))), 2)
        with self.assertRaises(ValueError):
            registro.configure_measure(self.s, "duena", radius_m=0)

    def test_evento_perdido(self):
        base = {"what": "x", "planned_at": "2026-01-16T10:00:00-03:00", "why_not": "y"}
        with self.assertRaises(ValueError):  # atribuido al transporte sin medida configurada
            registro.record_missed(self.s, "duena", {**base, "attribution": "transporte"})
        # Sin atribución explícita NO se vincula a la medida: el default es
        # 'indeterminado' y el sistema no atribuye por su cuenta.
        suelto = registro.record_missed(self.s, "duena", dict(base))
        self.assertEqual(suelto.payload["attribution"], "indeterminado")
        self.assertIsNone(suelto.payload["measure_hash"])

        m = registro.configure_measure(self.s, "duena")
        prueba = media.attach_file(self.s, "duena", b"audio crudo ficticio", original_name="a.m4a",
                                   media_type="audio/mp4", role="grabacion_audio")
        e = registro.record_missed(self.s, "duena", {
            "what": "Actividad ficticia", "planned_at": "2026-01-16T10:00:00-03:00",
            "place": {"label": "Lugar ficticio"}, "why_not": "Motivo ficticio",
            "attribution": "transporte", "confidence": "documentada",
            "date_source": "comprobante", "witness": "Testigo ficticio",
            "evidence": [prueba.payload["sha256"]]})
        self.assertEqual(e.payload["measure_hash"], m.entry_hash)
        with self.assertRaises(ValueError):  # vocabulario cerrado
            registro.record_missed(self.s, "duena", {**base, "attribution": "culpa de ellos"})
        self.assertIsNone(prueba.payload["exif_sidecar_sha256"])  # al audio no se le extrae nada
        with self.assertRaises(ValueError):
            registro.record_missed(self.s, "duena", {"what": "x", "planned_at": "2026-01-16T10:00:00-03:00",
                                                     "why_not": "y", "evidence": ["f" * 64]})

    def test_gastos_sin_float_y_totales_exactos(self):
        t = trips.record_trip(self.s, "duena", fabrica.viaje(mode="taxi", line=None, internal_number=None))
        comp = media.attach_file(self.s, "duena", b"comprobante ficticio", original_name="c.pdf",
                                 media_type="application/pdf", role="comprobante")
        base = {"currency": "ARS", "paid_by": "Persona ficticia", "concept": "Taxi ficticio",
                "spent_at": "2026-01-15T09:30:00-03:00"}
        registro.record_expense(self.s, "duena", {**base, "amount": "0.10", "related_to": t.entry_hash,
                                                  "receipt_sha256": comp.payload["sha256"]})
        g = registro.record_expense(self.s, "duena", {**base, "amount": "0.20"})
        registro.record_expense(self.s, "duena", {**base, "amount": "5.00", "currency": "USD"})
        r = registro.current_records(self.s)
        self.assertEqual(r["expense_totals"], {"ARS": "0.30", "USD": "5.00"})
        registro.retract_record(self.s, "duena", g.entry_hash, "cargado dos veces")
        self.assertEqual(registro.current_records(self.s)["expense_totals"]["ARS"], "0.10")
        with self.assertRaises(ValueError):
            registro.record_expense(self.s, "duena", {**base, "amount": 12.5})
        with self.assertRaises(ValueError):
            registro.record_expense(self.s, "duena", {**base, "amount": "1", "related_to": "0" * 64})

    def test_correccion_no_pisa(self):
        registro.configure_measure(self.s, "duena")
        e = registro.record_missed(self.s, "duena", {"what": "A", "planned_at": "2026-01-16T10:00:00-03:00",
                                                     "why_not": "B"})
        registro.correct_record(self.s, "duena", e.entry_hash, {"what": "A corregido"}, "precisión")
        r = registro.current_records(self.s)["missed"][0]
        self.assertEqual(r["current"]["what"], "A corregido")
        self.assertEqual(self.s.by_hash(e.entry_hash).payload["what"], "A")
        with self.assertRaises(ValueError):
            registro.correct_record(self.s, "duena", e.entry_hash, {"inventado": 1}, "x")
        self.assertTrue(self.s.verify().ok)

    def test_grabacion_de_video_por_hash(self):
        data = b"\x00\x00\x00\x18ftypmp42video crudo ficticio"
        e = media.attach_file(self.s, "duena", data, original_name="v.mp4", media_type="video/mp4",
                              role="grabacion_video")
        self.assertEqual(self.s.get_blob(e.payload["sha256"]), data)
        with self.assertRaises(ValueError):
            media.attach_file(self.s, "duena", b"x", original_name="v", media_type="x", role="inventado")


if __name__ == "__main__":
    unittest.main()
