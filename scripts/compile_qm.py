#!/usr/bin/env python3
"""Zero-dependency compiler from Qt Linguist XML (.ts) to binary Qt (.qm) files."""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from pathlib import Path

_QM_MAGIC = bytes.fromhex("3cb86418caef9c95cd211cbf60a1bddd")


def _qt_elf_hash(data: bytes) -> int:
    h = 0
    for byte in data:
        h = (h << 4) + byte
        high = h & 0xF0000000
        if high:
            h ^= high >> 24
        h &= ~high
    return h or 1


def compile_ts_to_qm(ts_path: Path, qm_path: Path | None = None) -> Path:
    """Compile a Qt Linguist `.ts` catalog into a `.qm` binary file loadable by QTranslator."""
    tree = ET.parse(ts_path)
    root = tree.getroot()
    language = (root.attrib.get("language") or "en_US").encode("utf-8")

    msg_buf = bytearray()
    offsets: list[tuple[int, int]] = []

    for ctx_el in root.findall("context"):
        ctx_name = (ctx_el.findtext("name") or "").encode("utf-8") + b"\x00"
        for msg_el in ctx_el.findall("message"):
            source = msg_el.findtext("source") or ""
            trans_el = msg_el.find("translation")
            if trans_el is None:
                continue
            if trans_el.attrib.get("type") == "unfinished" and not (trans_el.text or "").strip():
                continue
            translation = trans_el.text or ""
            if not translation:
                continue
            comment = msg_el.findtext("comment") or ""

            src_raw = source.encode("utf-8")
            cmt_raw = comment.encode("utf-8")
            src_b = src_raw + b"\x00"
            cmt_b = cmt_raw + b"\x00"
            trn_utf16 = translation.encode("utf-16-be")

            offset = len(msg_buf)
            msg_buf += b"\x03" + struct.pack(">I", len(trn_utf16)) + trn_utf16
            msg_buf += b"\x06" + struct.pack(">I", len(src_b)) + src_b
            msg_buf += b"\x07" + struct.pack(">I", len(ctx_b := ctx_name)) + ctx_b
            msg_buf += b"\x08" + struct.pack(">I", len(cmt_b)) + cmt_b
            msg_buf += b"\x01"
            offsets.append((_qt_elf_hash(src_raw + cmt_raw), offset))

    offsets.sort(key=lambda pair: pair[0])
    hash_buf = b"".join(struct.pack(">II", h, off) for h, off in offsets)

    out = bytearray(_QM_MAGIC)
    out += b"\xa7" + struct.pack(">I", len(language)) + language
    out += b"\x42" + struct.pack(">I", len(hash_buf)) + hash_buf
    out += b"\x69" + struct.pack(">I", len(msg_buf)) + msg_buf

    target = qm_path or ts_path.with_suffix(".qm")
    target.write_bytes(bytes(out))
    return target


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    i18n_dir = repo_root / "i18n"
    for ts_file in sorted(i18n_dir.glob("*.ts")):
        qm_file = compile_ts_to_qm(ts_file)
        print(f"Compiled {ts_file.name} -> {qm_file.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
