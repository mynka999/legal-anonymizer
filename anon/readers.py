# -*- coding: utf-8 -*-
"""Чтение документов: txt/md, docx (с картой параграфов), pdf (+OCR для сканов)."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

SUPPORTED_EXT = {".txt", ".md", ".docx", ".pdf"}

TESSERACT_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]


def find_tesseract() -> str | None:
    p = shutil.which("tesseract")
    if p:
        return p
    for c in TESSERACT_CANDIDATES:
        if os.path.exists(c):
            return c
    return None


@dataclass
class DocxData:
    document: object                 # docx.Document
    paragraphs: list = field(default_factory=list)   # объекты Paragraph в порядке текста
    offsets: list = field(default_factory=list)      # старт каждого параграфа в общем тексте


@dataclass
class LoadedDoc:
    path: str
    kind: str            # txt | docx | pdf
    text: str
    docx: DocxData | None = None
    ocr_used: bool = False
    warnings: list = field(default_factory=list)


def load(path: str) -> LoadedDoc:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".md"):
        return _load_text(path)
    if ext == ".docx":
        return _load_docx(path)
    if ext == ".pdf":
        return _load_pdf(path)
    raise ValueError(f"Неподдерживаемый формат: {ext}")


def _load_text(path: str) -> LoadedDoc:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return LoadedDoc(path, "txt", raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return LoadedDoc(path, "txt", raw.decode("utf-8", errors="replace"),
                     warnings=["Кодировка определена неточно, проверьте текст"])


def _iter_paragraphs(container):
    """Все параграфы: тело, таблицы (рекурсивно)."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    for child in container.iter_inner_content():
        if isinstance(child, Paragraph):
            yield child
        elif isinstance(child, Table):
            for row in child.rows:
                for cell in row.cells:
                    yield from _iter_paragraphs(cell)


def _load_docx(path: str) -> LoadedDoc:
    import docx
    document = docx.Document(path)
    data = DocxData(document=document)
    parts = []
    pos = 0
    sources = [document]
    for section in document.sections:
        sources.extend([section.header, section.footer])
    for src in sources:
        for para in _iter_paragraphs(src):
            data.paragraphs.append(para)
            data.offsets.append(pos)
            parts.append(para.text)
            pos += len(para.text) + 1  # +1 за \n
    return LoadedDoc(path, "docx", "\n".join(parts), docx=data)


def _load_pdf(path: str) -> LoadedDoc:
    import fitz  # pymupdf
    doc = fitz.open(path)
    pages = [page.get_text("text") for page in doc]
    total_chars = sum(len(p.strip()) for p in pages)
    warnings = []
    ocr_used = False
    # если текстового слоя почти нет — это скан, включаем OCR
    if total_chars < 25 * len(pages):
        tess = find_tesseract()
        if tess is None:
            doc.close()
            raise RuntimeError(
                "PDF без текстового слоя (скан), а Tesseract OCR не найден.\n"
                "Установите Tesseract или обработайте файл вручную."
            )
        pages = [_ocr_page(doc, i, tess) for i in range(len(doc))]
        ocr_used = True
        warnings.append("Текст получен через OCR — возможны ошибки распознавания")
    doc.close()
    text = "\n\n".join(p.strip() for p in pages)
    return LoadedDoc(path, "pdf", text, ocr_used=ocr_used, warnings=warnings)


def _ocr_page(doc, page_index: int, tesseract: str) -> str:
    page = doc[page_index]
    pix = page.get_pixmap(dpi=300)
    with tempfile.TemporaryDirectory() as td:
        img = os.path.join(td, "page.png")
        pix.save(img)
        res = subprocess.run(
            [tesseract, img, "stdout", "-l", "rus+eng", "--psm", "4"],
            capture_output=True, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return res.stdout.decode("utf-8", errors="replace")


def collect_files(folder: str) -> list[str]:
    """Файлы поддерживаемых форматов в папке (без рекурсии в скрытые/служебные)."""
    out = []
    for name in sorted(os.listdir(folder)):
        p = os.path.join(folder, name)
        if os.path.isfile(p) and os.path.splitext(name)[1].lower() in SUPPORTED_EXT:
            if ".anon" in name.lower() or name.startswith("~$"):
                continue
            out.append(p)
    return out
