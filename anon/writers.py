# -*- coding: utf-8 -*-
"""Сохранение результатов обезличивания и восстановления."""
from __future__ import annotations

import os

from . import engine


def anon_output_path(src_path: str, out_dir: str | None = None) -> str:
    """file.docx -> file.anon.docx; file.pdf -> file.anon.md (pdf не пересобираем)."""
    folder, name = os.path.split(src_path)
    base, ext = os.path.splitext(name)
    ext = ext.lower()
    if ext == ".pdf":
        ext = ".md"
    return os.path.join(out_dir or folder, f"{base}.anon{ext}")


def restored_output_path(src_path: str) -> str:
    folder, name = os.path.split(src_path)
    base, ext = os.path.splitext(name)
    base = base.replace(".anon", "")
    return os.path.join(folder, f"{base}.restored{ext}")


def save_anonymized(loaded, entities, out_path: str) -> None:
    if loaded.kind == "docx" and out_path.lower().endswith(".docx"):
        document = engine.anonymize_docx(loaded, entities)
        document.save(out_path)
    else:
        text = engine.anonymize_text(loaded.text, entities)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)


def save_text(text: str, out_path: str) -> None:
    if out_path.lower().endswith(".docx"):
        import docx
        document = docx.Document()
        for line in text.split("\n"):
            document.add_paragraph(line)
        document.save(out_path)
    else:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)
