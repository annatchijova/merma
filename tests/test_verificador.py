# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

from merma import anchor, chain, expediente, media, registro, trips
from merma.canonical import canonical_bytes
from merma.export import export_bundle
from tests import fabrica

ROOT = Path(__file__).resolve().parent.parent


def cargar_verificador():
    spec = importlib.util.spec_from_file_location("verificar_aislado", ROOT / "verificar.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


V = cargar_verificador()


def correr(*args):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = V.main(list(args))
    return code, out.getvalue()


class Verificador(unittest.TestCase):
    def setUp(self):
        s = fabrica.store()
        foto = media.attach_file(s, "duena", fabrica.jpeg_con_exif(), original_name="f.jpg",
                                 media_type="image/jpeg")
        t = trips.record_trip(s, "duena", fabrica.viaje(photo_sha256=foto.payload["sha256"]))
        trips.correct_trip(s, "duena", t.entry_hash, {"line": "998"}, "error de tipeo")
        expediente.ingest_document(s, "duena", fabrica.eml(), "m.eml")
        expediente.add_citation(s, "duena", "D-0001", {"type": "header", "field": "Date"}, "Fecha")
        registro.configure_measure(s, "duena")
        comp = media.attach_file(s, "duena", b"comprobante ficticio", original_name="c.pdf",
                                 media_type="application/pdf", role="comprobante")
        miss = registro.record_missed(s, "duena", {"what": "A", "planned_at": "2026-01-16T10:00:00-03:00",
                                                   "why_not": "B", "evidence": [comp.payload["sha256"]]})
        registro.record_expense(s, "duena", {"amount": "100.00", "currency": "ARS", "paid_by": "P",
                                             "concept": "Taxi ficticio",
                                             "spent_at": "2026-01-15T09:30:00-03:00",
                                             "receipt_sha256": comp.payload["sha256"],
                                             "related_to": miss.entry_hash})
        seq, h = s.head()
        anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                             token=fabrica.tsr_falso(bytes.fromhex(h)), authority="tsa-falsa")
        self.s = s
        self.out = Path(tempfile.mkdtemp()) / "paquete"
        export_bundle(s, "duena", self.out)
        self.key = Path(tempfile.mkdtemp()) / "clave.bin"
        self.key.write_bytes(fabrica.KEY)

    def test_paquete_verifica(self):
        code, out = correr(str(self.out / "bundle.json"), "--hmac-key-file", str(self.key))
        self.assertEqual(code, 0, out)
        self.assertIn("VERIFICACIÓN: OK", out)
        self.assertTrue((self.out / "verificar.py").exists())

    def test_negativa_edicion_en_el_paquete(self):
        b = json.loads((self.out / "bundle.json").read_text())
        for e in b["entries"]:
            if e["envelope"]["event_type"] == "trip.recorded":
                e["envelope"]["payload"]["destination"] = "Otro lugar"
        (self.out / "bundle.json").write_text(json.dumps(b))
        code, out = correr(str(self.out / "bundle.json"))
        self.assertEqual(code, 1)
        self.assertIn("edición detectada", out)

    def test_negativa_archivo_cambiado(self):
        p = next(x for x in (self.out / "blobs").rglob("*") if x.is_file())
        os.chmod(p, 0o644)
        p.write_bytes(p.read_bytes() + b"!")
        code, out = correr(str(self.out / "bundle.json"))
        self.assertEqual(code, 1)
        self.assertIn("fue modificado", out)

    def test_negativa_clave_equivocada(self):
        k = self.key.with_name("otra.bin")
        k.write_bytes(b"z" * 32)
        self.assertEqual(correr(str(self.out / "bundle.json"), "--hmac-key-file", str(k))[0], 1)

    def test_negativa_gasto_inflado(self):
        b = json.loads((self.out / "bundle.json").read_text())
        for e in b["entries"]:
            if e["envelope"]["event_type"] == "expense.recorded":
                e["envelope"]["payload"]["amount"] = "1000.00"
        (self.out / "bundle.json").write_text(json.dumps(b))
        code, out = correr(str(self.out / "bundle.json"))
        self.assertEqual(code, 1)
        self.assertIn("edición detectada", out)

    def test_negativa_referencia_inventada(self):
        """Una entrada nueva que cita un comprobante nunca adjuntado se marca aunque el hash cierre."""
        b = json.loads((self.out / "bundle.json").read_text())
        b["entries"] = b["entries"][:-1]
        last = b["entries"][-1]
        env = {"ledger_id": b["ledger_id"], "seq": len(b["entries"]), "prev_hash": last["entry_hash"],
               "event_type": "expense.recorded", "actor": "duena",
               "received_at": "2099-01-01T00:00:00.000000+00:00",
               "payload": {"amount": "1.00", "currency": "ARS", "paid_by": "x", "concept": "x",
                           "spent_at": {"utc": "x", "original": "x"}, "receipt_sha256": "e" * 64,
                           "related_to": None}}
        h = chain.entry_hash(env)
        b["entries"].append({"envelope": env, "entry_hash": h, "entry_hmac": None})
        b["head"] = {"seq": env["seq"], "entry_hash": h}
        (self.out / "bundle.json").write_text(json.dumps(b))
        code, out = correr(str(self.out / "bundle.json"))
        self.assertEqual(code, 1)
        self.assertIn("comprobante no adjuntado", out)

    def test_mismos_bytes_que_la_app(self):
        """Las dos copias de la forma canónica tienen que coincidir byte a byte."""
        casos = [{"ñ": "ü", "a": [1, None, True, {"z": "日本", "b": -3}]},
                 {"emoji": "\U0001F600", "esc": "comillas \" y \\ barra", "n": 10**20}]
        for c in casos:
            self.assertEqual(V.canonical_bytes(c), canonical_bytes(c))
        for item in self.s.export_entries():
            self.assertEqual(V.hashlib.sha256(V.canonical_bytes(item["envelope"])).hexdigest(),
                             chain.entry_hash(item["envelope"]))

    def test_sha256sums(self):
        import hashlib
        for line in (self.out / "SHA256SUMS.txt").read_text().splitlines():
            h, name = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((self.out / name).read_bytes()).hexdigest(), h)

    def test_export_no_pisa(self):
        with self.assertRaises(FileExistsError):
            export_bundle(self.s, "duena", self.out)


if __name__ == "__main__":
    unittest.main()
