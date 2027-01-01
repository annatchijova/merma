"""
Pruebas de coherencia entre hechos, períodos y correcciones.

La cadena no puede afirmar "no hubo nada" sobre días con hechos, contar en una
carga retrospectiva lo que no le corresponde, ni conservar un vínculo con la
medida después de corregir la atribución que lo justificaba. La app lo
impide y el verificador lo comprueba por su cuenta, sobre cadenas que la app
no habría escrito.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import tempfile
import unittest
from pathlib import Path

from merma import registro, trips
from merma.export import export_bundle
from tests import fabrica

import verificar

DESDE, HASTA = "2025-11-13T00:00:00-03:00", "2025-11-30T23:59:59-03:00"
ADENTRO, AFUERA = "2025-11-20T18:00:00-03:00", "2025-12-20T18:00:00-03:00"


def verificado(store):
    out = Path(tempfile.mkdtemp(prefix="merma-coh-")) / "paquete"
    export_bundle(store, "duena", out)
    return verificar.verify(json.loads((out / "bundle.json").read_text("utf-8")),
                            fabrica.KEY, out / "blobs")


def perdido(store, cuando=ADENTRO, **kw):
    return registro.record_missed(store, "duena", {"what": "x", "planned_at": cuando,
                                                   "why_not": "y", **kw})


class Base(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def abrir(self):
        return registro.open_backfill(self.s, "duena", period_from=DESDE, period_to=HASTA,
                                      sources=["memoria"], reason="Carga inicial")

    def cerrar_periodo(self, desde=DESDE, hasta=HASTA):
        return registro.close_period(self.s, "duena", period_from=desde, period_to=hasta)


class ParteNegativo(Base):
    def test_no_afirma_nada_sobre_dias_que_no_pasaron(self):
        with self.assertRaises(ValueError):
            self.cerrar_periodo(hasta="2026-02-01T00:00:00-03:00")

    def test_no_niega_hechos_ya_registrados(self):
        casos = {
            "evento": lambda s: perdido(s),
            "gasto": lambda s: registro.record_expense(s, "duena", {
                "amount": "1.00", "currency": "ARS", "paid_by": "P", "concept": "c",
                "spent_at": ADENTRO}),
            "viaje": lambda s: trips.record_trip(s, "duena", fabrica.viaje(declared_at=ADENTRO))}
        for nombre, cargar in casos.items():
            with self.subTest(nombre):
                self.s = fabrica.store()
                cargar(self.s)
                with self.assertRaises(ValueError):
                    self.cerrar_periodo()

    def test_lo_retirado_o_corregido_a_otra_fecha_no_cuenta(self):
        a, b = perdido(self.s), perdido(self.s)
        registro.retract_record(self.s, "duena", a.entry_hash, "error")
        registro.correct_record(self.s, "duena", b.entry_hash, {"planned_at": AFUERA}, "otra fecha")
        self.cerrar_periodo()
        self.assertTrue(verificado(self.s)["ok"])

    def test_un_hecho_recordado_despues_se_acepta_y_queda_a_la_vista(self):
        self.cerrar_periodo()
        perdido(self.s)
        self.assertEqual(registro.current_records(self.s)["periods_closed"][0]["contradicted_by"], 1)
        r = verificado(self.s)
        self.assertTrue(r["ok"], r["errors"])
        self.assertTrue(any("parte negativo" in w for w in r["warnings"]))


class CuentaDeLaCarga(Base):
    def test_cuenta_los_viajes_y_separa_lo_que_cae_fuera(self):
        perdido(self.s)  # anterior a la apertura: no es de la carga
        self.abrir()
        perdido(self.s)
        perdido(self.s, AFUERA)
        trips.record_trip(self.s, "duena", fabrica.viaje(declared_at=ADENTRO))
        c = registro.close_backfill(self.s, "duena").payload
        self.assertEqual((c["entries"], c["outside_period"]), (2, 1))
        r = verificado(self.s)
        self.assertTrue(r["ok"], r["errors"])

    def test_el_verificador_recuenta(self):
        o = self.abrir()
        perdido(self.s)
        self.s.append("backfill.closed", "duena", {"opened": o.entry_hash, "entries": 9,
                                                   "outside_period": 0})
        r = verificado(self.s)
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("no coincide con lo cargado", r["errors"][0])

    def test_no_se_abre_hasta_una_fecha_futura(self):
        with self.assertRaises(ValueError):
            registro.open_backfill(self.s, "duena", period_from=DESDE, sources=["memoria"],
                                   period_to="2026-06-01T00:00:00-03:00", reason="x")


class VinculoDespuesDeCorregir(Base):
    def setUp(self):
        super().setUp()
        registro.configure_measure(self.s, "duena", valid_from="2025-12-01T00:00:00-03:00")

    def actual(self):
        return registro.current_records(self.s)["missed"][0]["current"]

    def test_corregir_la_atribucion_quita_y_pone_el_vinculo(self):
        e = perdido(self.s, AFUERA, attribution="transporte")
        registro.correct_record(self.s, "duena", e.entry_hash, {"attribution": "salud"}, "fue salud")
        self.assertIsNone(self.actual()["measure_hash"])
        registro.correct_record(self.s, "duena", e.entry_hash, {"attribution": "transporte"}, "no")
        self.assertTrue(self.actual()["measure_hash"])
        r = verificado(self.s)
        self.assertTrue(r["ok"], r["errors"])

    def test_corregir_la_fecha_recalcula_la_vigencia(self):
        e = perdido(self.s, AFUERA, attribution="transporte")
        self.assertTrue(self.actual()["measure_in_force"])
        registro.correct_record(self.s, "duena", e.entry_hash, {"planned_at": ADENTRO}, "fecha")
        self.assertFalse(self.actual()["measure_in_force"])
        self.assertEqual(registro.current_records(self.s)["missed"][0]["retrospective_days"], 55)
        self.assertTrue(verificado(self.s)["ok"])

    def test_el_verificador_detecta_un_vinculo_que_quedo_viejo(self):
        for cambios, texto in (({"attribution": "salud"}, "vinculo"),
                               ({"planned_at": {"original": ADENTRO,
                                                "utc": "2025-11-20T21:00:00.000000Z"}}, "vigencia")):
            with self.subTest(texto):
                self.setUp()
                e = perdido(self.s, AFUERA, attribution="transporte")
                self.s.append("record.corrected", "duena", {
                    "target": e.entry_hash, "target_type": "missed.recorded",
                    "changes": cambios, "reason": "x"})
                r = verificado(self.s)
                self.assertEqual(len(r["errors"]), 1, r["errors"])
                self.assertIn(texto, r["errors"][0])


if __name__ == "__main__":
    unittest.main()
