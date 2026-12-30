# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import unittest

from merma import expediente
from merma.transcribe import NullTranscriber, TranscriberUnavailable, WhisperCLIAdapter
from tests import fabrica


class Expediente(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        self.mail = expediente.ingest_document(self.s, "duena", fabrica.eml(), "mensaje.eml")
        self.pdf = expediente.ingest_document(self.s, "duena", fabrica.pdf(3), "escrito.pdf")
        self.audio = expediente.ingest_document(self.s, "duena", b"RIFF....WAVEfalso", "grabacion.wav")

    def test_rotulos_y_metadatos(self):
        self.assertEqual(self.mail.payload["doc_id"], "D-0001")
        self.assertEqual(self.mail.payload["kind"], "eml")
        self.assertEqual(self.mail.payload["derived_metadata"]["headers"]["Subject"], "Mensaje de prueba")
        self.assertEqual(self.pdf.payload["derived_metadata"]["pages"], 3)
        self.assertEqual(self.pdf.payload["derived_metadata"]["pages_quality"], "estimado")
        self.assertEqual(self.audio.payload["kind"], "audio")

    def test_duplicado_rechazado(self):
        with self.assertRaises(ValueError):
            expediente.ingest_document(self.s, "duena", fabrica.eml(), "copia.eml")

    def test_citas_con_localizador_valido(self):
        c = expediente.add_citation(self.s, "duena", "D-0002",
                                    {"type": "page_paragraph", "page": 2, "paragraph": 1},
                                    "Afirmación de prueba", quote="fragmento")
        self.assertEqual(c.payload["citation_id"], "C-0001")
        self.assertIsNotNone(c.payload["quote_sha256"])
        expediente.add_citation(self.s, "duena", "D-0003",
                                {"type": "time", "start_ms": 192000, "end_ms": 220000}, "Otra")
        idx = expediente.build_index(self.s)
        self.assertEqual(idx["citations"][0]["where"], "pág. 2, párr. 1")
        self.assertEqual(idx["citations"][1]["where"], "00:03:12 a 00:03:40")
        self.assertIn("C-0001", expediente.render_markdown(idx))
        self.assertIn("id='D-0002'", expediente.render_html(idx))

    def test_localizador_invalido(self):
        with self.assertRaises(ValueError):
            expediente.add_citation(self.s, "duena", "D-0003", {"type": "page", "page": 1}, "x")
        with self.assertRaises(ValueError):
            expediente.add_citation(self.s, "duena", "D-0003",
                                    {"type": "time", "start_ms": 10, "end_ms": 5}, "x")
        with self.assertRaises(ValueError):
            expediente.add_citation(self.s, "duena", "D-0999", {"type": "page", "page": 1}, "x")

    def test_correccion_de_cita(self):
        expediente.add_citation(self.s, "duena", "D-0001", {"type": "paragraph", "paragraph": 1}, "A")
        expediente.correct_citation(self.s, "duena", "C-0001",
                                    {"locator": {"type": "paragraph", "paragraph": 2}}, "era el segundo")
        c = expediente.build_index(self.s)["citations"][0]
        self.assertEqual(c["where"], "párr. 2")
        self.assertEqual(len(c["corrections"]), 1)

    def test_transcripcion_es_derivado(self):
        e = expediente.attach_transcript(self.s, "duena", "D-0003", fabrica.TranscriptorFalso())
        t = json.loads(self.s.get_blob(e.payload["transcript_sha256"]))
        self.assertEqual(t["segments"][0]["text"], "texto sintetico")
        self.assertEqual(e.payload["audio_sha256"], self.audio.payload["sha256"])
        with self.assertRaises(ValueError):
            expediente.attach_transcript(self.s, "duena", "D-0001", NullTranscriber())

    def test_whisper_ausente_lo_dice(self):
        import shutil
        if shutil.which("whisper"):
            self.skipTest("whisper instalado")
        with self.assertRaises(TranscriberUnavailable):
            WhisperCLIAdapter().transcribe(b"x", ".wav")


if __name__ == "__main__":
    unittest.main()
