# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

#!/usr/bin/env python3
"""
Arma un registro con datos SINTÉTICOS, lo exporta y lo verifica.

    python3 ejemplos/demo.py /tmp/demo-merma

Deja en esa carpeta: datos/ (la base y los archivos) y paquete/ (el export
que se entrega, con verificar.py adentro).
"""

import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from merma import access, anchor, expediente, media, registro, trips  # noqa: E402
from merma.export import export_bundle  # noqa: E402
from merma.store import Store  # noqa: E402
from tests import fabrica  # noqa: E402


def main(dest: str) -> int:
    base = Path(dest)
    if base.exists() and any(base.iterdir()):
        print(f"{base} no está vacía.")
        return 1
    key = secrets.token_bytes(32)
    base.mkdir(parents=True, exist_ok=True)
    (base / "clave-hmac-demo.bin").write_bytes(key)
    s = Store(base / "datos", hmac_key=key)
    s.open_ledger("ledger-demo", "duena", "registro de demostración con datos sintéticos")

    foto = media.attach_file(s, "duena", fabrica.jpeg_con_exif(), original_name="foto.jpg",
                             media_type="image/jpeg")
    t = trips.record_trip(s, "duena", fabrica.viaje(photo_sha256=foto.payload["sha256"]),
                          client_event_id="demo-0001")
    trips.correct_trip(s, "duena", t.entry_hash, {"internal_number": "0001"}, "error de tipeo")
    trips.record_trip(s, "duena", fabrica.viaje(mode="subte", line="Z", internal_number=None,
                                                declared_at="2026-01-15T18:00:00-03:00",
                                                device_captured_at="2026-01-15T18:01:00-03:00"))

    registro.configure_measure(s, "duena", label="medida ficticia de demostración")
    trips.record_trip(s, "duena", fabrica.viaje(
        declared_location={"label": "Lugar ficticio", "lat": "-10.000000", "lon": "-20.000000"},
        device_location_raw={"source": "navegador", "lat": "-10.050000", "lon": "-20.000000",
                             "accuracy_m": 20}))
    grab = media.attach_file(s, "duena", b"audio crudo ficticio", original_name="grabacion.m4a",
                             media_type="audio/mp4", role="grabacion_audio")
    perdido = registro.record_missed(s, "duena", {
        "what": "Actividad ficticia", "planned_at": "2026-01-16T10:00:00-03:00",
        "why_not": "Motivo ficticio", "evidence": [grab.payload["sha256"]]})
    registro.record_expense(s, "duena", {
        "amount": "1500.00", "currency": "ARS", "paid_by": "Persona ficticia",
        "concept": "Taxi ficticio", "spent_at": "2026-01-15T09:30:00-03:00",
        "related_to": perdido.entry_hash})

    expediente.ingest_document(s, "duena", fabrica.eml(), "mensaje-ficticio.eml")
    expediente.ingest_document(s, "duena", fabrica.pdf(3), "escrito-ficticio.pdf")
    expediente.ingest_document(s, "duena", b"RIFF....WAVEsintetico", "audio-ficticio.wav")
    expediente.attach_transcript(s, "duena", "D-0003", fabrica.TranscriptorFalso())
    expediente.add_citation(s, "duena", "D-0001", {"type": "header", "field": "Date"},
                            "El mensaje ficticio tiene fecha 15/01/2026.")
    expediente.add_citation(s, "duena", "D-0002", {"type": "page_paragraph", "page": 2, "paragraph": 1},
                            "Afirmación ficticia que se apoya en la página 2.", quote="Primer parrafo.")
    expediente.add_citation(s, "duena", "D-0003", {"type": "time", "start_ms": 0, "end_ms": 1500},
                            "Afirmación ficticia que se apoya en el audio.")

    access.approve_reader(s, "duena", "lectora@ejemplo.invalid", "rol de prueba")
    access.log_read(s, "lectora@ejemplo.invalid", "expediente")

    seq, h = s.head()
    anchor.record_anchor(s, "duena", method="rfc3161", anchored_seq=seq, anchored_hash=h,
                         token=fabrica.tsr_falso(bytes.fromhex(h)),
                         authority="TSA FALSA (demo: no es una firma real)")

    idx = expediente.build_index(s)
    (base / "indice.md").write_text(expediente.render_markdown(idx), "utf-8")
    (base / "indice.html").write_text(expediente.render_html(idx), "utf-8")

    out = export_bundle(s, "duena", base / "paquete")
    print(f"Paquete en {out}\n")
    return subprocess.call([sys.executable, "-I", str(out / "verificar.py"), str(out / "bundle.json"),
                            "--hmac-key-file", str(base / "clave-hmac-demo.bin")])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "demo-merma"))
