"""Parser incremental de streams JSON provenientes de rpm.Rpm.list_fd."""

from __future__ import annotations

import codecs
import json
from typing import Any


class IncrementalJsonObjectParser:
    """Decodifica un flujo continuo de objetos JSON (concatenados o NDJSON)."""

    def __init__(self) -> None:
        self._utf8 = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._decoder = json.JSONDecoder()
        self._buffer = ""

    def feed(self, chunk: bytes) -> list[dict[str, Any]]:
        """Agrega bytes del pipe y devuelve los objetos JSON completos leídos."""
        if not chunk:
            return []
        self._buffer += self._utf8.decode(chunk, final=False)
        return self._drain(final=False)

    def finish(self) -> list[dict[str, Any]]:
        """Vacía el decodificador UTF-8 y valida que no queden datos truncados."""
        self._buffer += self._utf8.decode(b"", final=True)
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> list[dict[str, Any]]:
        objects: list[dict[str, Any]] = []
        buf = self._buffer
        length = len(buf)
        pos = 0

        while pos < length:
            while pos < length and buf[pos].isspace():
                pos += 1
            if pos >= length:
                break

            try:
                obj, end_pos = self._decoder.raw_decode(buf, pos)
            except json.JSONDecodeError as exc:
                if not final and self._is_likely_incomplete(buf[pos:]):
                    break
                raise ValueError(f"Error al parsear flujo JSON de list_fd: {exc}") from exc

            if not isinstance(obj, dict):
                raise ValueError(f"Se esperaba un objeto JSON dict, se recibió {type(obj).__name__}")
            objects.append(obj)
            pos = end_pos

        self._buffer = buf[pos:] if pos < length else ""
        return objects

    @staticmethod
    def _is_likely_incomplete(tail: str) -> bool:
        """Determina si el fragmento restante puede completarse con futuros bytes."""
        stripped = tail.lstrip()
        return not stripped or stripped[0] == "{"
