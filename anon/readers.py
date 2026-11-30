# -*- coding: utf-8 -*-
"""Чтение документов: txt/md, docx (с картой параграфов), pdf (+OCR для сканов)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field

SUPPORTED_EXT = {".txt", ".md", ".docx", ".pdf"}

TESSERACT_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]


def _bundle_dirs() -> list[str]:
    """Каталоги, где может лежать встроенный движок: рядом с exe и в исходниках."""
    dirs = []
    if getattr(sys, "frozen", False):          # собранный exe (PyInstaller)
        dirs.append(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
        dirs.append(os.path.dirname(sys.executable))
    else:                                       # запуск из исходников
        dirs.append(os.path.join(os.path.dirname(os.path.dirname(__file__)), "vendor"))
    return dirs


def resolve_tesseract() -> tuple[str | None, str | None]:
    """Возвращает (путь к tesseract.exe, папка tessdata или None).

    Приоритет у встроенного движка (работает без установки Tesseract у пользователя),
    затем — системная установка.
    """
    for base in _bundle_dirs():
        exe = os.path.join(base, "tesseract", "tesseract.exe")
        if os.path.exists(exe):
            tessdata = os.path.join(base, "tesseract", "tessdata")
            return exe, (tessdata if os.path.isdir(tessdata) else None)
    p = shutil.which("tesseract")
    if p:
        return p, None
    for c in TESSERACT_CANDIDATES:
        if os.path.exists(c):
            return c, None
    return None, None


def find_tesseract() -> str | None:
    return resolve_tesseract()[0]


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


def _iter_paragraphs(container, _seen=None):
    """Все параграфы: тело, таблицы (рекурсивно). Объединённые ячейки — один раз."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    # храним сами элементы <w:tc>, а не id(): элементы живут в множестве, поэтому
    # прокси lxml не пересоздаются и разные ячейки не путаются
    seen = set() if _seen is None else _seen
    for child in container.iter_inner_content():
        if isinstance(child, Paragraph):
            yield child
        elif isinstance(child, Table):
            for row in child.rows:
                for cell in row.cells:
                    if cell._tc in seen:
                        continue
                    seen.add(cell._tc)
                    yield from _iter_paragraphs(cell, seen)


def _accept_revisions(element) -> None:
    """Режим правок и элементы управления содержимым: удалённое (w:del) убираем,
    вставленное (w:ins) и содержимое w:sdt поднимаем на уровень выше — иначе
    python-docx их не читает, и текст в них остаётся необезличенным."""
    from docx.oxml.ns import qn
    for d in list(element.iter(qn("w:del"), qn("w:moveFrom"))):
        d.getparent().remove(d)
    for tag in ("w:ins", "w:moveTo", "w:sdt"):
        for w in list(element.iter(qn(tag))):
            parent = w.getparent()
            if parent is None:
                continue
            inner = w.find(qn("w:sdtContent")) if tag == "w:sdt" else w
            if inner is None:
                parent.remove(w)
                continue
            idx = parent.index(w)
            for child in list(inner):
                parent.insert(idx, child)
                idx += 1
            parent.remove(w)


def _header_footer_parts(document):
    """Колонтитулы всех видов (обычный, первой страницы, чётных страниц).

    Пустой (связанный с предыдущим) колонтитул не трогаем: обращение к его тексту
    в python-docx создаёт новую часть из шаблона — в собранном exe шаблонов
    не было, и такие документы не открывались. Одна и та же часть — один раз.
    """
    out, seen = [], set()
    for section in document.sections:
        for hf in (section.header, section.first_page_header, section.even_page_header,
                   section.footer, section.first_page_footer, section.even_page_footer):
            try:
                if hf.is_linked_to_previous:
                    continue
                part = hf.part
            except Exception:
                continue
            if id(part) in seen:
                continue
            seen.add(id(part))
            out.append(hf)
    return out


def _load_docx(path: str) -> LoadedDoc:
    import docx
    document = docx.Document(path)
    _accept_revisions(document.element)
    for hf in _header_footer_parts(document):
        _accept_revisions(hf._element)
    data = DocxData(document=document)
    parts = []
    pos = 0
    sources = [document] + _header_footer_parts(document)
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
        tess, tessdata = resolve_tesseract()
        if tess is None:
            doc.close()
            raise RuntimeError(
                "PDF без текстового слоя (скан), а движок OCR не найден.\n"
                "Обработайте файл вручную или используйте сборку со встроенным OCR."
            )
        pages = [_ocr_page(doc, i, tess, tessdata) for i in range(len(doc))]
        ocr_used = True
        warnings.append("Текст получен через OCR — возможны ошибки распознавания")
    doc.close()
    text = "\n\n".join(p.strip() for p in pages)
    return LoadedDoc(path, "pdf", text, ocr_used=ocr_used, warnings=warnings)


def _ocr_page(doc, page_index: int, tesseract: str,
              tessdata: str | None = None) -> str:
    page = doc[page_index]
    pix = page.get_pixmap(dpi=300)
    with tempfile.TemporaryDirectory() as td:
        img = os.path.join(td, "page.png")
        pix.save(img)
        cmd = [tesseract, img, "stdout", "-l", "rus+eng", "--psm", "4"]
        if tessdata:
            cmd += ["--tessdata-dir", tessdata]
        res = subprocess.run(
            cmd, capture_output=True, timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return res.stdout.decode("utf-8", errors="replace")


def collect_files(folder: str) -> list[str]:
    """Файлы поддерживаемых форматов в папке (без рекурсии в скрытые/служебные)."""
    out = []
    for name in sorted(os.listdir(folder)):
        p = os.path.join(folder, name)
        if os.path.isfile(p) and os.path.splitext(name)[1].lower() in SUPPORTED_EXT:
            low = name.lower()
            if (low.startswith("~$") or low.startswith(".")
                    or ".anon." in low or ".restored." in low):
                continue
            out.append(p)
    return out
