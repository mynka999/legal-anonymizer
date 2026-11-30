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
    if base.lower().endswith(".anon"):
        base = base[:-5]
    return os.path.join(folder, f"{base}.restored{ext}")


def save_anonymized(loaded, entities, out_path: str) -> list[str]:
    """Сохраняет обезличенный файл. Возвращает значения, оставшиеся открытыми (docx)."""
    if loaded.kind == "docx" and out_path.lower().endswith(".docx"):
        document = engine.anonymize_docx(loaded, entities)
        leaks = engine.find_leaks(loaded, entities)
        document.save(out_path)
        _sanitize_package(out_path)
        return sorted(set(leaks) | set(_scan_package(out_path, entities)))
    text = engine.anonymize_text(loaded.text, entities)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    return []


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


def _sanitize_package(path: str) -> None:
    """Свойства приложения, пользовательские свойства, customXml и авторы
    примечаний — тоже данные: чистим или убираем из пакета."""
    import re
    import shutil
    import zipfile
    tmp = path + ".tmp"

    def drop(n: str) -> bool:
        return n == "docProps/custom.xml" or n.startswith("customXml/")

    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            if drop(name):
                continue
            data = zin.read(name)
            if name == "docProps/app.xml":
                # все текстовые значения с названиями и именами — пустые
                data = re.sub(rb"<(Company|Manager|HyperlinkBase|Template)>[^<]*</\1>",
                              rb"<\1></\1>", data)
                data = re.sub(rb"<vt:lpstr>[^<]*</vt:lpstr>", b"<vt:lpstr></vt:lpstr>", data)
            elif name == "[Content_Types].xml":
                data = re.sub(rb'<Override[^>]*PartName="/(?:docProps/custom\.xml|customXml/[^"]*)"[^>]*/>',
                              b"", data)
            elif name.endswith(".rels"):
                data = re.sub(rb'<Relationship[^>]*Target="(?:/|\.\./)?(?:docProps/custom\.xml|customXml/[^"]*)"[^>]*/>',
                              b"", data)
            elif re.match(r"word/[^/]+\.xml$", name):
                data = re.sub(rb'(w15?:(?:author|initials|userId|date))="[^"]*"', rb'\1=""', data)
            zout.writestr(item, data)
    shutil.move(tmp, path)


def _scan_package(path: str, entities) -> list[str]:
    """Проверка всего пакета docx после замены.

    XML разбирается (сущности раскодированы), текст абзаца склеивается из всех
    runs, адреса связей URL-декодируются. Часть, которую не удалось разобрать, —
    тоже сигнал.
    """
    import re
    import zipfile
    import xml.etree.ElementTree as ET
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    values = {e.text for e in entities if e.enabled and e.tag and len(e.text.strip()) >= 3}
    lows = {v: v.lower() for v in values}
    found = set()
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            low = name.lower()
            if low.endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".emf", ".wmf",
                             ".tif", ".tiff", ".svg", ".odttf", ".ttf")):
                continue  # картинки и шрифты: текста нет
            if not low.endswith((".xml", ".rels", ".vml")):
                # встроенные объекты (Excel, OLE, altChunk) не проверить — сигнал
                found.add(f"(встроенный объект не проверен: {name})")
                continue
            try:
                root = ET.fromstring(z.read(name))
            except ET.ParseError:
                found.add(f"(не удалось проверить часть {name})")
                continue
            if re.search(r"word/(footnotes|endnotes|comments\w*)\.xml$", low) and \
                    any((t.text or "").strip() for t in root.iter(W + "t")):
                found.add(f"(сноски или примечания не обезличиваются: {name})")
            if any(el.tag == W + "txbxContent" for el in root.iter()):
                found.add(f"(надписи в документе не обезличиваются: {name})")
            chunks = []
            for el in root.iter():
                if el.tail and el.tail.strip():
                    chunks.append(el.tail)
                if el.tag == W + "p":
                    chunks.append("".join(t.text or "" for t in el.iter(W + "t")))
                for k, v in el.attrib.items():
                    dv = engine.full_unquote(v)
                    if k == "Target" and "%" in dv and "External" in el.attrib.get("TargetMode", ""):
                        found.add(f"(не удалось раскодировать адрес ссылки в {name})")
                    chunks.append(dv)
                if el.text and el.tag != W + "t":
                    chunks.append(el.text)
            hay = "\n".join(chunks).lower()
            for v, lv in lows.items():
                if lv in hay:
                    found.add(v)
    return sorted(found)
