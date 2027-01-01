"""
Copia coherente del registro, por la salida estándar y en formato tar.

Corre en el servidor. Usa la API de respaldo de SQLite: copiar el archivo a
mano con el servidor escribiendo puede dar una base rota. Los blobs son
inmutables y se copian DESPUÉS de la base, así que nunca falta uno citado.
Incluye la clave HMAC: sin ella la copia no se puede verificar entera. Por
eso la copia se cifra del lado que la recibe (respaldo.sh).
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path


def main(data: str, key: str) -> None:
    root = Path(data)
    with tempfile.TemporaryDirectory() as tmp:
        copia = Path(tmp) / "ledger.sqlite3"
        origen = sqlite3.connect(f"file:{root / 'ledger.sqlite3'}?mode=ro", uri=True)
        destino = sqlite3.connect(copia)
        origen.backup(destino)
        destino.close()
        origen.close()
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
            tar.add(copia, "datos/ledger.sqlite3")
            tar.add(root / "blobs", "datos/blobs")
            tar.add(key, "hmac.key")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
