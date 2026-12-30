"""
Índice del expediente: cada afirmación lleva a su prueba exacta.

- Documento (doc.ingested): mail .eml, PDF, audio u otro. Entra con su
  SHA-256 y un rótulo estable (D-0001, D-0002...). El mismo archivo no
  entra dos veces.
- Cita (citation.added): rótulo C-0001, lo que se afirma, el documento y
  el LOCALIZADOR exacto (página, párrafo, línea, encabezado del mail o
  tramo de tiempo del audio). Opcionalmente, el fragmento textual con su
  propio hash.
- Transcripción (transcript.attached): derivado del audio, con motor y
  parámetros. Una cita a un audio puede apuntar a un segmento.

Los metadatos que se extraen (encabezados del mail, cantidad de páginas)
son derivados y se rotulan como tales. La cantidad de páginas de un PDF se
estima sin dependencias y se marca "estimado".
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import hashlib
import html
import re
from email import policy
from email.parser import BytesHeaderParser
from pathlib import PurePath
from typing import Any

from .canonical import canonical_bytes
from .store import Store
from .transcribe import Transcriber

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac", ".aac", ".amr"}
LOCATORS = {
    "eml": {"header", "paragraph", "line", "attachment"},
    "pdf": {"page", "page_paragraph", "page_line"},
    "audio": {"time"},
    "other": {"page", "paragraph", "line", "time"},
}


def detect_kind(name: str, data: bytes) -> str:
    ext = PurePath(name).suffix.lower()
    if data.startswith(b"%PDF-"):
        return "pdf"
    if ext == ".eml":
        return "eml"
    if ext in AUDIO_EXT:
        return "audio"
    return "other"


def eml_metadata(data: bytes) -> dict[str, Any]:
    h = BytesHeaderParser(policy=policy.default).parsebytes(data)
    keep = ("Message-ID", "Date", "From", "To", "Cc", "Subject", "In-Reply-To")
    return {"extractor": "email.parser/encabezados",
            "headers": {k: str(h[k]) for k in keep if h[k] is not None}}


def pdf_metadata(data: bytes) -> dict[str, Any]:
    n = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
    return {"extractor": "conteo /Type /Page (sin dependencias)",
            "pages": n, "pages_quality": "estimado",
            "note": "Un PDF comprimido con object streams puede contar mal; "
                    "verificar con un lector antes de citar."}


def _next_label(store: Store, event_type: str, field: str, prefix: str) -> str:
    n = sum(1 for _ in store.entries((event_type,)))
    return f"{prefix}{n + 1:04d}"


def documents(store: Store) -> dict[str, dict[str, Any]]:
    return {e.payload["doc_id"]: {**e.payload, "seq": e.seq, "entry_hash": e.entry_hash}
            for e in store.entries(("doc.ingested",))}


def ingest_document(store: Store, owner: str, data: bytes, filename: str, *,
                    source_note: str | None = None):
    if not data:
        raise ValueError("Documento vacío.")
    sha = hashlib.sha256(data).hexdigest()
    for d in documents(store).values():
        if d["sha256"] == sha:
            raise ValueError(f"Ese archivo ya está en el expediente como {d['doc_id']}.")
    store.put_blob(data)
    kind = detect_kind(filename, data)
    meta: dict[str, Any] = {}
    if kind == "eml":
        meta = eml_metadata(data)
    elif kind == "pdf":
        meta = pdf_metadata(data)
    return store.append("doc.ingested", owner, {
        "doc_id": _next_label(store, "doc.ingested", "doc_id", "D-"),
        "sha256": sha, "size": len(data), "filename": PurePath(filename).name[:255],
        "kind": kind, "derived_metadata": meta, "source_note": source_note,
    })


def _check_locator(kind: str, loc: dict[str, Any]) -> dict[str, Any]:
    t = loc.get("type")
    if t not in LOCATORS[kind]:
        raise ValueError(f"Un documento {kind} no se cita por {t!r}. "
                         f"Opciones: {sorted(LOCATORS[kind])}.")
    ints = {"page": ("page",), "page_paragraph": ("page", "paragraph"),
            "page_line": ("page", "line"), "paragraph": ("paragraph",),
            "line": ("line",), "time": ("start_ms", "end_ms"),
            "attachment": ("index",)}.get(t, ())
    for k in ints:
        if not isinstance(loc.get(k), int) or isinstance(loc.get(k), bool) or loc[k] < 0:
            raise ValueError(f"Localizador {t}: {k} tiene que ser entero >= 0.")
    if t == "time" and loc["end_ms"] < loc["start_ms"]:
        raise ValueError("El tramo de tiempo termina antes de empezar.")
    if t == "header" and not isinstance(loc.get("field"), str):
        raise ValueError("Localizador header: falta el nombre del encabezado.")
    allowed = set(ints) | {"type", "field", "segment"}
    return {k: v for k, v in loc.items() if k in allowed}


def add_citation(store: Store, owner: str, doc_id: str, locator: dict[str, Any],
                 claim: str, quote: str | None = None):
    docs = documents(store)
    if doc_id not in docs:
        raise ValueError(f"No existe el documento {doc_id}.")
    if not claim or not claim.strip():
        raise ValueError("Una cita sin afirmación no le dice nada a quien lee.")
    return store.append("citation.added", owner, {
        "citation_id": _next_label(store, "citation.added", "citation_id", "C-"),
        "doc_id": doc_id, "doc_sha256": docs[doc_id]["sha256"],
        "locator": _check_locator(docs[doc_id]["kind"], locator),
        "claim": claim.strip()[:2000],
        "quote": quote,
        "quote_sha256": hashlib.sha256(quote.encode("utf-8")).hexdigest() if quote else None,
    })


def correct_citation(store: Store, owner: str, citation_id: str,
                     changes: dict[str, Any], reason: str):
    cits = {e.payload["citation_id"]: e for e in store.entries(("citation.added",))}
    if citation_id not in cits:
        raise ValueError(f"No existe la cita {citation_id}.")
    if not reason:
        raise ValueError("Toda corrección lleva motivo.")
    base = cits[citation_id].payload
    out: dict[str, Any] = {}
    if "locator" in changes:
        kind = documents(store)[base["doc_id"]]["kind"]
        out["locator"] = _check_locator(kind, changes["locator"])
    if "claim" in changes:
        out["claim"] = changes["claim"].strip()[:2000]
    if not out:
        raise ValueError("Una corrección sin cambios no es una corrección.")
    return store.append("citation.corrected", owner, {
        "citation_id": citation_id, "corrects": cits[citation_id].entry_hash,
        "changes": out, "reason": reason})


def attach_transcript(store: Store, owner: str, doc_id: str, transcriber: Transcriber):
    docs = documents(store)
    d = docs.get(doc_id)
    if d is None or d["kind"] != "audio":
        raise ValueError("Sólo se transcribe un documento de audio del expediente.")
    result = transcriber.transcribe(store.get_blob(d["sha256"]),
                                    PurePath(d["filename"]).suffix.lower())
    tsha = store.put_blob(canonical_bytes(result))
    return store.append("transcript.attached", owner, {
        "doc_id": doc_id, "audio_sha256": d["sha256"], "transcript_sha256": tsha,
        "engine": result.get("engine"), "model": result.get("model"),
        "params": result.get("params", {}), "segments": len(result.get("segments", [])),
        "note": "derivado automático; el audio es la prueba, el texto es una ayuda de lectura",
    })


# ---------------- índice ----------------

def fmt_ms(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def human_locator(loc: dict[str, Any]) -> str:
    t = loc["type"]
    return {
        "page": lambda: f"pág. {loc['page']}",
        "page_paragraph": lambda: f"pág. {loc['page']}, párr. {loc['paragraph']}",
        "page_line": lambda: f"pág. {loc['page']}, línea {loc['line']}",
        "paragraph": lambda: f"párr. {loc['paragraph']}",
        "line": lambda: f"línea {loc['line']}",
        "header": lambda: f"encabezado {loc['field']}",
        "attachment": lambda: f"adjunto n.º {loc['index']}",
        "time": lambda: f"{fmt_ms(loc['start_ms'])} a {fmt_ms(loc['end_ms'])}",
    }[t]()


def build_index(store: Store) -> dict[str, Any]:
    docs = documents(store)
    cits: dict[str, dict[str, Any]] = {}
    for e in store.entries(("citation.added", "citation.corrected")):
        p = e.payload
        if e.event_type == "citation.added":
            cits[p["citation_id"]] = {**p, "seq": e.seq, "entry_hash": e.entry_hash,
                                      "corrections": []}
        else:
            c = cits[p["citation_id"]]
            c.update(p["changes"])
            c["corrections"].append({"seq": e.seq, "reason": p["reason"]})
    transcripts = {e.payload["doc_id"]: e.payload
                   for e in store.entries(("transcript.attached",))}
    ordered = sorted(cits.values(), key=lambda c: c["citation_id"])
    return {
        "ledger_id": store.ledger_id,
        "documents": [{**docs[k], "transcript": transcripts.get(k)} for k in sorted(docs)],
        "citations": [{**c, "where": human_locator(c["locator"]),
                       "filename": docs[c["doc_id"]]["filename"]} for c in ordered],
    }


def render_markdown(idx: dict[str, Any]) -> str:
    out = ["# Índice del expediente", "",
           "Cada cita lleva al documento y al lugar exacto. Cada documento se "
           "comprueba con su SHA-256.", "", "## Citas", ""]
    for c in idx["citations"]:
        out.append(f"- **{c['citation_id']}** — {c['claim']}  ")
        out.append(f"  {c['doc_id']} ({c['filename']}), {c['where']}"
                   + (f"; corregida {len(c['corrections'])} vez/veces" if c["corrections"] else ""))
    out += ["", "## Documentos", "", "| Rótulo | Archivo | Tipo | SHA-256 |", "|---|---|---|---|"]
    for d in idx["documents"]:
        out.append(f"| {d['doc_id']} | {d['filename']} | {d['kind']} | `{d['sha256']}` |")
    return "\n".join(out) + "\n"


def render_html(idx: dict[str, Any]) -> str:
    e = html.escape
    rows = "".join(
        f"<tr id='{e(c['citation_id'])}'><td>{e(c['citation_id'])}</td><td>{e(c['claim'])}</td>"
        f"<td><a href='#{e(c['doc_id'])}'>{e(c['doc_id'])}</a></td><td>{e(c['where'])}</td></tr>"
        for c in idx["citations"])
    docs = "".join(
        f"<tr id='{e(d['doc_id'])}'><td>{e(d['doc_id'])}</td><td>{e(d['filename'])}</td>"
        f"<td>{e(d['kind'])}</td><td><code>{e(d['sha256'])}</code></td></tr>"
        for d in idx["documents"])
    return ("<!doctype html><meta charset='utf-8'><title>Índice del expediente</title>"
            "<h1>Índice del expediente</h1><h2>Citas</h2><table><tr><th>Cita</th>"
            f"<th>Afirmación</th><th>Documento</th><th>Lugar</th></tr>{rows}</table>"
            "<h2>Documentos</h2><table><tr><th>Rótulo</th><th>Archivo</th><th>Tipo</th>"
            f"<th>SHA-256</th></tr>{docs}</table>")
