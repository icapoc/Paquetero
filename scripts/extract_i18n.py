#!/usr/bin/env python3
"""Extract translatable strings (_tr and QCoreApplication.translate) into Qt Linguist .ts files."""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class ExtractedMessage:
    context: str
    source: str
    filename: str
    line: int


def _const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _detect_tr_context(tree: ast.AST, fallback: str) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_tr":
            for inner in ast.walk(node):
                if isinstance(inner, ast.Call):
                    func = inner.func
                    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                    if name == "translate" and inner.args:
                        ctx = _const_str(inner.args[0])
                        if ctx:
                            return ctx
    return fallback


def extract_from_tree(src_root: Path) -> list[ExtractedMessage]:
    messages: list[ExtractedMessage] = []
    for py_file in sorted(src_root.rglob("*.py")):
        rel_path = py_file.relative_to(src_root.parent).as_posix()
        source_text = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source_text, filename=rel_path)
        module_ctx = _detect_tr_context(tree, py_file.stem)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "_tr" and node.args:
                msg = _const_str(node.args[0])
                if msg:
                    messages.append(ExtractedMessage(module_ctx, msg, rel_path, node.lineno))
            elif isinstance(func, ast.Attribute) and func.attr == "translate" and len(node.args) >= 2:
                ctx = _const_str(node.args[0])
                msg = _const_str(node.args[1])
                if ctx and msg:
                    messages.append(ExtractedMessage(ctx, msg, rel_path, node.lineno))
    return messages


def _load_existing_translations(ts_path: Path) -> dict[tuple[str, str], str]:
    if not ts_path.is_file():
        return {}
    mapping: dict[tuple[str, str], str] = {}
    root = ET.parse(ts_path).getroot()
    for ctx_el in root.findall("context"):
        ctx_name = ctx_el.findtext("name") or ""
        for msg_el in ctx_el.findall("message"):
            src = msg_el.findtext("source") or ""
            trans_el = msg_el.find("translation")
            if trans_el is not None and trans_el.attrib.get("type") != "unfinished" and trans_el.text:
                mapping[(ctx_name, src)] = trans_el.text
    return mapping


def write_ts_file(
    messages: list[ExtractedMessage],
    language: str,
    out_path: Path,
    *,
    prefill_source: bool,
    existing: dict[tuple[str, str], str] | None = None,
) -> None:
    grouped: dict[str, dict[str, list[tuple[str, int]]]] = defaultdict(lambda: defaultdict(list))
    for item in messages:
        grouped[item.context][item.source].append((item.filename, item.line))

    existing_map = existing or {}
    root = ET.Element("TS", {"version": "2.1", "language": language})
    for context_name in sorted(grouped):
        ctx_el = ET.SubElement(root, "context")
        name_el = ET.SubElement(ctx_el, "name")
        name_el.text = context_name
        for source_str, locs in grouped[context_name].items():
            msg_el = ET.SubElement(ctx_el, "message")
            for fname, line_no in sorted(set(locs)):
                ET.SubElement(msg_el, "location", {"filename": f"../{fname}", "line": str(line_no)})
            src_el = ET.SubElement(msg_el, "source")
            src_el.text = source_str
            trans_el = ET.SubElement(msg_el, "translation")
            if (context_name, source_str) in existing_map:
                trans_el.text = existing_map[(context_name, source_str)]
            elif prefill_source:
                trans_el.text = source_str
            else:
                trans_el.set("type", "unfinished")

    ET.indent(root, space="    ")
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    doctype = b"<!DOCTYPE TS>\n"
    first_nl = xml_bytes.find(b"\n") + 1
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(xml_bytes[:first_nl] + doctype + xml_bytes[first_nl:] + b"\n")


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    src_root = repo_root / "src" / "paquetero"
    messages = extract_from_tree(src_root)
    unique_count = len({(m.context, m.source) for m in messages})
    en_path = repo_root / "i18n" / "paquetero_en.ts"
    es_path = repo_root / "i18n" / "paquetero_es.ts"
    existing_es = _load_existing_translations(es_path)
    write_ts_file(messages, "en_US", en_path, prefill_source=True)
    write_ts_file(messages, "es_ES", es_path, prefill_source=False, existing=existing_es)
    print(f"Extracted {unique_count} unique strings across {len(messages)} occurrences -> {en_path.name}, {es_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
