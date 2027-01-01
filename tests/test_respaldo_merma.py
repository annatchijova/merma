"""
Pruebas de la copia diaria: que sirva para restaurar y que delate un
registro rehecho, aunque el rehecho sea coherente por dentro.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from deploy.comprobar import comprobar
from merma import access, media
from merma.export import export_bundle
from tests import fabrica

import verificar

RAIZ = Path(__file__).resolve().parent.parent


class Respaldo(unittest.TestCase):
    def setUp(self):
        self.s = fabrica.store()
        self.dir = Path(tempfile.mkdtemp(prefix="merma-respaldo-"))
        self.clave = self.dir / "clave"
        self.clave.write_bytes(fabrica.KEY)
        self.visto = self.dir / "visto.json"
        media.attach_file(self.s, "duena", fabrica.jpeg_con_exif(),
                          original_name="a.jpg", media_type="image/jpeg", role="foto_viaje")

    def _copia(self, store=None):
        store = store or self.s
        out = Path(tempfile.mkdtemp(dir=self.dir))
        tar = subprocess.run([sys.executable, str(RAIZ / "deploy" / "instantanea.py"),
                              str(store.root), str(self.clave)], check=True,
                             capture_output=True).stdout
        subprocess.run(["tar", "-xf", "-", "-C", str(out)], input=tar, check=True)
        return out

    def _ver(self, copia):
        estado = comprobar(copia, self.visto)
        self.visto.write_text(json.dumps(estado), "utf-8")
        return estado

    def test_la_copia_verifica_y_continua_a_la_anterior(self):
        self.assertEqual(self._ver(self._copia())["hash"], self.s.head()[1])
        access.approve_reader(self.s, "duena", "a@ejemplo.test", "x")
        self.assertEqual(self._ver(self._copia())["seq"], self.s.head()[0])

    def test_un_archivo_cambiado_se_rechaza(self):
        copia = self._copia()
        blob = next(p for p in (copia / "datos" / "blobs").rglob("*") if p.is_file())
        os.chmod(blob, 0o600)
        blob.write_bytes(b"otra foto")
        with self.assertRaises(SystemExit):
            comprobar(copia, self.visto)

    def test_un_registro_rehecho_se_rechaza_aunque_sea_coherente(self):
        self._ver(self._copia())
        rehecho = fabrica.store()
        self.assertTrue(rehecho.verify().ok)
        with self.assertRaises(SystemExit):
            comprobar(self._copia(rehecho), self.visto)


class ElLinkDeUnLectorNoRompeElExport(unittest.TestCase):
    """token_sha256 es un archivo en un anclaje y una credencial en un link."""

    def test_exporta_y_verifica(self):
        s = fabrica.store()
        m = access.OutboxMailer(tempfile.mkdtemp(prefix="merma-outbox-"))
        access.approve_reader(s, "duena", "a@ejemplo.test", "x")
        access.request_link(s, "duena", "a@ejemplo.test", m, "http://x", floor_s=0)
        link = next(m.folder.iterdir()).read_text("utf-8").rsplit("t=", 1)[1].strip()
        access.redeem(s, link)
        out = Path(tempfile.mkdtemp(prefix="merma-export-")) / "paquete"
        export_bundle(s, "duena", out)
        r = verificar.verify(json.loads((out / "bundle.json").read_text("utf-8")),
                             fabrica.KEY, out / "blobs")
        self.assertTrue(r["ok"], r["errors"])


if __name__ == "__main__":
    unittest.main()
