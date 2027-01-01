"""
Pruebas de lo que MERMA agrega sobre el esqueleto: atribución con vocabulario
cerrado, parte negativo, carga retrospectiva y ventana de vigencia.

Casi todas son negativas: fijan lo que el sistema tiene que NEGARSE a hacer.
Un registro que atribuye de más se cae entero, así que el default importa
tanto como la validación.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import tempfile
import unittest
from pathlib import Path

from merma import registro
from merma.export import export_bundle
from tests import fabrica

import verificar

# Anterior al reloj congelado del fixture: simula un hecho cargado tarde.
PASADO = "2025-11-13T20:00:00-03:00"


class AtribucionPorDefecto(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_sin_atribucion_explicita_no_se_culpa_a_la_medida(self):
        """El camino cómodo no puede ser el que atribuye todo a la medida."""
        registro.configure_measure(self.s, "duena")
        e = registro.record_missed(self.s, "duena", {
            "what": "Cumpleaños ficticio", "planned_at": PASADO, "why_not": "Motivo ficticio"})
        self.assertEqual(e.payload["attribution"], "indeterminado")
        self.assertIsNone(e.payload["measure_hash"])

    def test_vocabulario_cerrado(self):
        registro.configure_measure(self.s, "duena")
        for malo in ("culpa de ellos", "", "TRANSPORTE", 1, True):
            with self.assertRaises(ValueError):
                registro.record_missed(self.s, "duena", {
                    "what": "x", "planned_at": PASADO, "why_not": "y", "attribution": malo})

    def test_transporte_exige_medida_configurada(self):
        with self.assertRaises(ValueError):
            registro.record_missed(self.s, "duena", {
                "what": "x", "planned_at": PASADO, "why_not": "y", "attribution": "transporte"})

    def test_resumen_separa_atribuciones(self):
        registro.configure_measure(self.s, "duena")
        for attr in ("transporte", "transporte", "miedo", "salud", None):
            registro.record_missed(self.s, "duena", {
                "what": "x", "planned_at": PASADO, "why_not": "y",
                **({"attribution": attr} if attr else {})})
        r = registro.current_records(self.s)
        self.assertEqual(r["missed_by_attribution"]["transporte"], 2)
        self.assertEqual(r["missed_by_attribution"]["miedo"], 1)
        self.assertEqual(r["missed_by_attribution"]["indeterminado"], 1)
        self.assertEqual(r["missed_by_attribution"]["dinero"], 0)


class VentanaDeVigencia(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_vigencia_invertida_se_rechaza(self):
        with self.assertRaises(ValueError):
            registro.configure_measure(self.s, "duena",
                                       valid_from="2025-11-13T00:00:00-03:00",
                                       valid_until="2025-11-01T00:00:00-03:00")

    def test_evento_fuera_de_vigencia_queda_marcado(self):
        """No se bloquea: se registra que la medida no regía ese día."""
        registro.configure_measure(self.s, "duena",
                                   valid_from="2025-11-14T00:00:00-03:00",
                                   valid_until="2026-05-13T00:00:00-03:00")
        e = registro.record_missed(self.s, "duena", {
            "what": "x", "planned_at": PASADO, "why_not": "y", "attribution": "transporte"})
        self.assertFalse(e.payload["measure_in_force"])


class ParteNegativo(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_cierra_un_periodo(self):
        e = registro.close_period(self.s, "duena", period_from="2025-12-01T00:00:00-03:00",
                                  period_to="2025-12-07T23:59:59-03:00")
        self.assertEqual(e.event_type, "period.closed")
        self.assertEqual(len(registro.current_records(self.s)["periods_closed"]), 1)

    def test_periodo_invertido_se_rechaza(self):
        with self.assertRaises(ValueError):
            registro.close_period(self.s, "duena", period_from="2025-12-07T00:00:00-03:00",
                                  period_to="2025-12-01T00:00:00-03:00")


class CargaRetrospectiva(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()

    def test_abre_cuenta_y_cierra(self):
        registro.configure_measure(self.s, "duena")
        registro.open_backfill(self.s, "duena", period_from=PASADO,
                               period_to="2026-01-14T00:00:00-03:00",
                               sources=["comprobante", "mensaje"], reason="Carga inicial")
        for _ in range(3):
            registro.record_missed(self.s, "duena", {
                "what": "x", "planned_at": PASADO, "why_not": "y"})
        cierre = registro.close_backfill(self.s, "duena")
        self.assertEqual(cierre.payload["entries"], 3)

    def test_no_se_abre_dos_veces_ni_se_cierra_sin_abrir(self):
        with self.assertRaises(ValueError):
            registro.close_backfill(self.s, "duena")
        kw = dict(period_from=PASADO, period_to="2026-01-14T00:00:00-03:00",
                  sources=["memoria"], reason="x")
        registro.open_backfill(self.s, "duena", **kw)
        with self.assertRaises(ValueError):
            registro.open_backfill(self.s, "duena", **kw)

    def test_fuente_desconocida_se_rechaza(self):
        with self.assertRaises(ValueError):
            registro.open_backfill(self.s, "duena", period_from=PASADO,
                                   period_to="2026-01-14T00:00:00-03:00",
                                   sources=["intuicion"], reason="x")

    def test_distancia_entre_el_hecho_y_su_registro_queda_a_la_vista(self):
        registro.record_missed(self.s, "duena", {
            "what": "x", "planned_at": PASADO, "why_not": "y", "date_source": "memoria"})
        item = registro.current_records(self.s)["missed"][0]
        self.assertGreater(item["retrospective_days"], 30)


def _bundle(store):
    """Exporta a un directorio temporal y devuelve el bundle ya parseado."""
    out = Path(tempfile.mkdtemp(prefix="merma-export-")) / "paquete"
    export_bundle(store, "duena", out)
    return json.loads((out / "bundle.json").read_text("utf-8"))


class ElVerificadorValidaElVocabulario(unittest.TestCase):
    """Si sólo lo valida la app, el resumen no es verificable por un tercero."""

    def test_atribucion_adulterada_en_el_export_falla(self):
        s = fabrica.store()
        registro.configure_measure(s, "duena")
        registro.record_missed(s, "duena", {
            "what": "x", "planned_at": PASADO, "why_not": "y", "attribution": "miedo"})
        bundle = _bundle(s)
        for item in bundle["entries"]:
            env = item["envelope"]
            if env["event_type"] == "missed.recorded":
                env["payload"]["attribution"] = "culpa de ellos"
        r = verificar.verify(bundle)
        self.assertFalse(r["ok"])
        self.assertTrue(any("vocabulario cerrado" in e for e in r["errors"]), r["errors"])

    def test_vinculo_a_la_medida_incoherente_falla(self):
        s = fabrica.store()
        registro.configure_measure(s, "duena")
        registro.record_missed(s, "duena", {
            "what": "x", "planned_at": PASADO, "why_not": "y", "attribution": "miedo"})
        bundle = _bundle(s)
        for item in bundle["entries"]:
            env = item["envelope"]
            if env["event_type"] == "missed.recorded":
                env["payload"]["attribution"] = "transporte"
        r = verificar.verify(bundle)
        self.assertFalse(r["ok"])
        self.assertTrue(any("vinculo con la medida" in e for e in r["errors"]), r["errors"])


if __name__ == "__main__":
    unittest.main()
