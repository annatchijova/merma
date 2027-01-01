"""
Comprueba una copia recién bajada antes de darla por buena.

1. La cadena verifica con su clave HMAC, y cada archivo citado está y coincide.
2. La copia CONTINÚA a la anterior: la última entrada que esta máquina ya
   había visto sigue ahí, con el mismo hash. Si alguien rehízo el registro en
   el servidor, aunque la cadena nueva sea coherente, acá se nota.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import verificar  # noqa: E402
from merma.export import build_bundle  # noqa: E402
from merma.store import Store  # noqa: E402


def comprobar(carpeta: str | Path, visto: str | Path) -> dict:
    carpeta, visto = Path(carpeta), Path(visto)
    if not (carpeta / "datos" / "ledger.sqlite3").is_file():
        raise SystemExit("La copia no trae el registro.")
    clave = (carpeta / "hmac.key").read_bytes()
    store = Store(carpeta / "datos", hmac_key=clave)
    r = verificar.verify(build_bundle(store), clave, carpeta / "datos" / "blobs")
    if not r["ok"]:
        raise SystemExit(f"La copia no verifica: {r['errors']}")
    if visto.exists():
        antes = json.loads(visto.read_text("utf-8"))
        fila = store.db.execute("SELECT entry_hash FROM events WHERE seq=?",
                                (antes["seq"],)).fetchone()
        if store.ledger_id != antes["ledger_id"] or fila is None or fila[0] != antes["hash"]:
            raise SystemExit("La copia NO continúa a la anterior: el registro del servidor "
                             "cambió por debajo. No se reemplaza nada; revisar a mano.")
    seq, h = store.head()
    estado = {"ledger_id": store.ledger_id, "seq": seq, "hash": h}
    store.close()
    return estado


def main() -> None:
    visto = Path(sys.argv[2])
    estado = comprobar(sys.argv[1], visto)
    nuevo = visto.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(estado), "utf-8")
    os.replace(nuevo, visto)
    print(f"Copia verificada hasta el seq {estado['seq']}.")


if __name__ == "__main__":
    main()
