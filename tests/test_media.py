# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import os
import unittest

from merma import media
from tests import fabrica


class Adjuntos(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        self.jpg = fabrica.jpeg_con_exif()

    def test_exif_al_lado_y_original_intacto(self):
        e = media.attach_file(self.s, "duena", self.jpg, original_name="f.jpg", media_type="image/jpeg")
        self.assertEqual(self.s.get_blob(e.payload["sha256"]), self.jpg)
        side = json.loads(self.s.get_blob(e.payload["exif_sidecar_sha256"]))
        self.assertTrue(side["found"])
        self.assertEqual(side["fields"]["Make"], "FabricanteFicticio")
        self.assertEqual(side["fields"]["DateTimeOriginal"], "2026:01:15 09:00:00")
        self.assertIn("No prueba dónde ni cuándo", side["limits"])

    def test_mismo_archivo_no_se_duplica(self):
        a = media.attach_file(self.s, "duena", self.jpg, original_name="f.jpg", media_type="image/jpeg")
        b = media.attach_file(self.s, "duena", self.jpg, original_name="g.jpg", media_type="image/jpeg")
        self.assertEqual(a.seq, b.seq)

    def test_negativa_blob_alterado_en_disco(self):
        e = media.attach_file(self.s, "duena", self.jpg, original_name="f.jpg", media_type="image/jpeg")
        p = self.s.blob_path(e.payload["sha256"])
        os.chmod(p, 0o644)
        p.write_bytes(self.jpg + b"x")
        with self.assertRaises(RuntimeError):
            self.s.get_blob(e.payload["sha256"])

    def test_sin_exif(self):
        self.assertFalse(media.extract_exif(b"no es un jpeg")["found"])
        self.assertFalse(media.extract_exif(b"\xff\xd8\xff\xd9")["found"])


if __name__ == "__main__":
    unittest.main()
