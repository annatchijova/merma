"""Escribe una exportación con datos inventados, para probar la imagen."""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from merma import media
from merma.export import export_bundle
from tests import fabrica

if __name__ == "__main__":
    s = fabrica.store()
    media.attach_file(s, "duena", fabrica.jpeg_con_exif(), original_name="foto-original.jpg",
                      media_type="image/jpeg", role="foto_viaje")
    export_bundle(s, "duena", sys.argv[1])
