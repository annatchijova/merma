"""
Export completo: lo que se entrega para que un tercero verifique sin el servidor.

    paquete/
      bundle.json      todas las entradas (sobre + hash + hmac), en JSON canónico
      blobs/aa/<sha>   cada archivo referenciado, byte a byte
      verificar.py     el verificador independiente (stdlib, offline)
      SHA256SUMS.txt   compatible con `sha256sum -c`

Determinista: con la misma cadena, los mismos bytes. La fecha del export
no va en el paquete; queda en la cadena como export.made.
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from .canonical import canonical_bytes
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
BLOB_FIELDS = ("sha256", "exif_sidecar_sha256", "transcript_sha256", "token_sha256",
               "receipt_sha256", "photo_sha256")


def referenced_blobs(entries: list[dict]) -> list[str]:
    found = set()
    for item in entries:
        p = item["envelope"]["payload"]
        for f in BLOB_FIELDS:
            # En token.issued/redeemed es el hash de una credencial, no un archivo.
            if f == "token_sha256" and item["envelope"]["event_type"] != "anchor.recorded":
                continue
            if isinstance(p.get(f), str) and len(p[f]) == 64:
                found.add(p[f])
        for h in p.get("evidence") or []:
            found.add(h)
    return sorted(found)


def build_bundle(store: Store) -> dict:
    head_seq, head_hash = store.head()
    return {"format": "merma-expediente/bundle/1", "ledger_id": store.ledger_id,
            "head": {"seq": head_seq, "entry_hash": head_hash},
            "entries": store.export_entries()}


def export_bundle(store: Store, owner: str, out_dir: str | Path) -> Path:
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} no está vacía; no piso exports anteriores.")
    out.mkdir(parents=True, exist_ok=True)
    store.append("export.made", owner, {"email": None, "scope": "completo"})
    bundle = build_bundle(store)
    entries = bundle["entries"]
    (out / "bundle.json").write_bytes(canonical_bytes(bundle))
    for sha in referenced_blobs(entries):
        dst = out / "blobs" / sha[:2] / sha
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(store.get_blob(sha))
    shutil.copyfile(ROOT / "verificar.py", out / "verificar.py")
    sums = []
    for p in sorted(x for x in out.rglob("*") if x.is_file() and x.name != "SHA256SUMS.txt"):
        sums.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}")
    (out / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", "utf-8")
    return out
