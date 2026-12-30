"""
Transcripción de audios crudos. Interfaz + adaptadores; el modelo no corre acá.

Una transcripción es un DERIVADO: nunca reemplaza el audio, que sigue siendo
la prueba. Se guarda con motor, modelo y parámetros, para que otra persona
pueda repetirla y comparar. Los segmentos (inicio y fin en milisegundos)
son lo que el índice cita: "minuto 03:12 a 03:40 del audio D-0042".
"""

# MERMA — Copyright (c) 2026 Anna Tchijova. Todos los derechos reservados.
# Código visible para auditar y verificar; no licenciado para uso. Ver LICENSE.

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Protocol


class TranscriberUnavailable(RuntimeError):
    pass


class Transcriber(Protocol):
    engine: str

    def transcribe(self, audio: bytes, suffix: str) -> dict[str, Any]:
        """Devuelve {engine, model, params, language, segments:[{start_ms,end_ms,text}]}."""
        ...


class NullTranscriber:
    """Deja constancia de que el audio NO se transcribió. No inventa texto."""
    engine = "ninguno"

    def transcribe(self, audio: bytes, suffix: str) -> dict[str, Any]:
        return {"engine": self.engine, "model": None, "params": {}, "language": None,
                "segments": [], "note": "sin transcribir"}


class WhisperCLIAdapter:
    """
    Llama al CLI `whisper` (openai-whisper) si está instalado. Parámetros fijos
    y declarados (temperature 0) para que el resultado sea repetible en lo
    posible. Instalarlo es decisión de la dueña del registro, no de este código.
    """
    engine = "openai-whisper-cli"

    def __init__(self, model: str = "medium", language: str = "es"):
        self.model = model
        self.language = language

    def transcribe(self, audio: bytes, suffix: str) -> dict[str, Any]:
        exe = shutil.which("whisper")
        if exe is None:
            raise TranscriberUnavailable("No está instalado el CLI `whisper`.")
        params = {"model": self.model, "language": self.language, "temperature": "0",
                  "condition_on_previous_text": "False"}
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / f"audio{suffix}"
            src.write_bytes(audio)
            subprocess.run([exe, str(src), "--model", self.model, "--language", self.language,
                            "--temperature", "0", "--condition_on_previous_text", "False",
                            "--output_format", "json", "--output_dir", td],
                           check=True, capture_output=True, timeout=6 * 3600)
            raw = json.loads((Path(td) / "audio.json").read_text("utf-8"))
        segs = [{"start_ms": int(round(s["start"] * 1000)),
                 "end_ms": int(round(s["end"] * 1000)),
                 "text": s["text"].strip()} for s in raw.get("segments", [])]
        return {"engine": self.engine, "model": self.model, "params": params,
                "language": raw.get("language", self.language), "segments": segs}
