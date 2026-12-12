"""Tests unitarios para IncrementalJsonObjectParser."""

from __future__ import annotations

import json
import unittest

from paquetero.backend.json_stream import IncrementalJsonObjectParser


class IncrementalJsonObjectParserTests(unittest.TestCase):
    def test_concatenated_and_ndjson_streams(self) -> None:
        raw = '{"name":"bash","arch":"x86_64"}{"name":"glibc","arch":"i686"}\n{"name":"zsh"}\n'
        parser = IncrementalJsonObjectParser()
        items = parser.feed(raw.encode("utf-8"))
        items.extend(parser.finish())
        self.assertEqual(
            items,
            [
                {"name": "bash", "arch": "x86_64"},
                {"name": "glibc", "arch": "i686"},
                {"name": "zsh"},
            ],
        )

    def test_one_byte_chunks_with_multibyte_utf8_and_nested_braces(self) -> None:
        payload_objs = [
            {
                "name": "paquete-ñ",
                "summary": 'Descripción con comillas "escapadas" y {llaves} 🚀',
                "nested": {"a": [1, 2, {"b": "áéíóú"}]},
            },
            {"name": "segundo", "install_size": 42},
        ]
        raw_bytes = "".join(json.dumps(obj, ensure_ascii=False) for obj in payload_objs).encode("utf-8")

        parser = IncrementalJsonObjectParser()
        decoded = []
        for idx in range(len(raw_bytes)):
            decoded.extend(parser.feed(raw_bytes[idx : idx + 1]))
        decoded.extend(parser.finish())

        self.assertEqual(decoded, payload_objs)

    def test_empty_and_whitespace_only(self) -> None:
        parser = IncrementalJsonObjectParser()
        self.assertEqual(parser.feed(b"   \n\t "), [])
        self.assertEqual(parser.finish(), [])

    def test_truncated_object_raises_on_finish(self) -> None:
        parser = IncrementalJsonObjectParser()
        self.assertEqual(parser.feed(b'{"name": "incompleto"'), [])
        with self.assertRaises(ValueError):
            parser.finish()

    def test_non_object_json_raises(self) -> None:
        parser = IncrementalJsonObjectParser()
        with self.assertRaises(ValueError):
            parser.feed(b'[1, 2, 3]')


if __name__ == "__main__":
    unittest.main()
