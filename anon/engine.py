# -*- coding: utf-8 -*-
"""Ядро: поиск сущностей, замена на теги, обратное восстановление."""
from __future__ import annotations

import re

from .detectors import detect_structured, detect_orgs_regex
from .entities import Entity, TagRegistry
from .ner import NerEngine, merge_person_keys

# приоритет при пересечении (больше — важнее): регулярки с чек-суммами точнее NER
PRIORITY = {
    "SNILS": 10, "ACCOUNT": 10, "OGRN": 10, "INN": 10, "PASSPORT": 9,
    "BIK": 9, "KPP": 9, "PHONE": 8, "EMAIL": 8, "ADDR": 7,
    "ORG": 5, "FIO": 5, "OTHER": 4,
}


class Analyzer:
    def __init__(self):
        self.ner = NerEngine()

    def detect(self, text: str) -> list[Entity]:
        entities = detect_structured(text)
        entities += detect_orgs_regex(text)
        entities += self.ner.detect(text)
        merge_person_keys(entities)
        entities = resolve_overlaps(entities)
        return resolve_overlaps(entities + propagate_occurrences(text, entities))


def propagate_occurrences(text: str, entities: list[Entity]) -> list[Entity]:
    """Найденное значение закрываем везде, где оно встречается в документе.

    Название или ФИО часто найдено в одном месте (в письме), а в другом месте
    (ячейке таблицы) пропущено — без этого оно осталось бы открытым.
    """
    taken = [(e.start, e.stop) for e in entities]
    extra: list[Entity] = []
    seen = set()
    for e in entities:
        if e.type not in ("FIO", "ORG", "ADDR") or len(e.text.strip()) < 4:
            continue
        if (e.type, e.text) in seen:
            continue
        seen.add((e.type, e.text))
        rx = re.compile(r"(?<![\w-])" + re.escape(e.text) + r"(?![\w-])")
        for m in rx.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            extra.append(Entity(e.type, m.start(), m.end(), e.text, e.norm_key,
                                norm_text=e.norm_text))
            taken.append((m.start(), m.end()))
    return extra


def resolve_overlaps(entities: list[Entity]) -> list[Entity]:
    """При пересечении спанов выигрывает высокий приоритет, затем длина."""
    ordered = sorted(
        entities,
        key=lambda e: (-PRIORITY.get(e.type, 0), -(e.stop - e.start), e.start),
    )
    chosen: list[Entity] = []
    for e in ordered:
        if not any(e.overlaps(c) for c in chosen):
            chosen.append(e)
    chosen.sort(key=lambda e: e.start)
    return chosen


def find_manual_occurrences(text: str, fragment: str) -> list[tuple[int, int]]:
    """Все вхождения строки (для ручного добавления сущности)."""
    out = []
    start = 0
    while True:
        i = text.find(fragment, start)
        if i < 0:
            break
        out.append((i, i + len(fragment)))
        start = i + len(fragment)
    return out


def apply_tags(entities: list[Entity], registry: TagRegistry) -> None:
    """Присвоить теги всем сущностям (в порядке появления в тексте).

    Теги получают и выключенные сущности — чтобы при включении типа обратно
    не пришлось пересчитывать нумерацию. В файл соответствий попадают
    только реально использованные теги.
    """
    for e in sorted(entities, key=lambda x: x.start):
        registry.assign(e)


def anonymize_text(text: str, entities: list[Entity]) -> str:
    """Замена включённых сущностей на теги. Теги должны быть уже присвоены."""
    active = [e for e in entities if e.enabled and e.tag]
    out = text
    for e in sorted(active, key=lambda x: x.start, reverse=True):
        out = out[:e.start] + e.tag + out[e.stop:]
    return out


# ---------- docx: замена с сохранением форматирования ----------

def anonymize_docx(loaded, entities: list[Entity]):
    """Заменяет сущности в объекте Document (по карте параграфов). Возвращает Document."""
    data = loaded.docx
    active = sorted(
        (e for e in entities if e.enabled and e.tag),
        key=lambda x: x.start,
    )
    # раскладываем глобальные спаны по параграфам
    per_para: dict[int, list[tuple[int, int, str]]] = {}
    for e in active:
        first = True
        for idx in range(len(data.paragraphs)):
            p_start = data.offsets[idx]
            p_end = p_start + len(data.paragraphs[idx].text)
            if e.stop <= p_start or e.start >= p_end:
                continue
            # сущность может пересекать границу абзаца или ячейки: тег ставим
            # в первый кусок, остальные куски вычищаем — открытым ничего не остаётся
            a = max(e.start, p_start) - p_start
            b = min(e.stop, p_end) - p_start
            if b > a:
                per_para.setdefault(idx, []).append((a, b, e.tag if first else ""))
                first = False
    for idx, repls in per_para.items():
        _replace_in_paragraph(data.paragraphs[idx], repls)
    _drop_leaking_links(data, active)
    _clear_core_properties(data.document)
    return data.document


def _clear_core_properties(document) -> None:
    """Автор, последний редактор, название и прочие свойства файла — тоже данные."""
    cp = document.core_properties
    for name in ("author", "last_modified_by", "title", "subject", "keywords",
                 "comments", "category", "content_status", "identifier"):
        try:
            setattr(cp, name, "")
        except Exception:
            pass


def full_unquote(value: str, limit: int = 10) -> str:
    """URL-декодирование до неизменного результата (многократное кодирование)."""
    from urllib.parse import unquote
    for _ in range(limit):
        nxt = unquote(value)
        if nxt == value:
            break
        value = nxt
    return value


def _drop_leaking_links(data, active: list[Entity]) -> None:
    """Адрес гиперссылки (mailto:…, сайт) хранится отдельно от текста ссылки —
    если в нём есть закрытое значение, отвязываем ссылку от адреса."""
    from docx.oxml.ns import qn
    values = [e.text.lower() for e in active if len(e.text.strip()) >= 3]
    tag_rx = re.compile(r"\[[А-ЯЁA-Z]+\d+\]")
    for p in data.paragraphs:
        for h in p._p.findall(qn("w:hyperlink")):
            rid = h.get(qn("r:id"))
            if not rid:
                continue
            try:
                target = full_unquote(p.part.rels[rid].target_ref).lower()
            except Exception:
                target = ""
            if "%" in target:
                target = ""  # не раскодировалось до конца — не проверить, отвязываем
            shown = "".join(t.text or "" for t in h.iter(qn("w:t")))
            # текст ссылки закрыт тегом или в адресе есть закрытое значение —
            # адрес надёжно не проверить, отвязываем ссылку
            if tag_rx.search(shown) or not target or any(v in target for v in values):
                del h.attrib[qn("r:id")]
                try:
                    p.part.drop_rel(rid)
                except Exception:
                    pass


def _paragraph_runs(paragraph) -> list:
    """Runs параграфа в порядке текста, включая runs внутри гиперссылок.

    paragraph.text в python-docx включает текст гиперссылок, а paragraph.runs — нет;
    без этого координаты съезжают и e-mail-ссылка остаётся открытой.
    """
    from docx.text.run import Run
    out = []
    try:
        items = list(paragraph.iter_inner_content())
    except AttributeError:
        return list(paragraph.runs)
    for item in items:
        if isinstance(item, Run):
            out.append(item)
        else:
            out.extend(getattr(item, "runs", []))
    return out


def find_leaks(loaded, entities: list[Entity]) -> list[str]:
    """Проверка после замены: какие значения включённых сущностей остались в docx."""
    data = loaded.docx
    if data is None:
        return []
    texts = "\n".join(p.text for p in data.paragraphs)
    left = set()
    for e in entities:
        if e.enabled and e.tag and len(e.text.strip()) >= 3 and e.text in texts:
            left.add(e.text)
    return sorted(left)


def _replace_in_paragraph(paragraph, replacements: list[tuple[int, int, str]]):
    """Замена по локальным координатам с сохранением форматирования runs."""
    for start, stop, tag in sorted(replacements, key=lambda r: r[0], reverse=True):
        runs = _paragraph_runs(paragraph)
        pos = 0
        spans = []  # (run, run_start, run_end)
        for r in runs:
            spans.append((r, pos, pos + len(r.text)))
            pos += len(r.text)
        affected = [(r, a, b) for r, a, b in spans if a < stop and start < b]
        if not affected:
            continue
        first_run, fa, _ = affected[0]
        last_run, la, lb = affected[-1]
        head = first_run.text[: start - fa]
        tail = last_run.text[stop - la:] if stop - la <= len(last_run.text) else ""
        if first_run is last_run:
            first_run.text = head + tag + tail
        else:
            first_run.text = head + tag
            for r, _, _ in affected[1:-1]:
                r.text = ""
            last_run.text = tail


# ---------- восстановление ----------

def deanonymize_text(text: str, mapping: dict) -> tuple[str, list[str]]:
    """Замена тегов на исходные значения. Возвращает (текст, не найденные теги)."""
    out = text
    for tag, rec in mapping["tags"].items():
        label_num = tag.strip("[]")
        # терпимо к искажениям LLM: [ ФИО1 ], [ФИО 1], **[ФИО1]**
        m = re.match(r"([А-ЯЁA-Z]+)(\d+)", label_num)
        if not m:
            continue
        rx = re.compile(r"\[\s*" + m.group(1) + r"\s*" + m.group(2) + r"\s*\]")
        out = rx.sub(rec["canonical"].replace("\\", "\\\\"), out)
    leftover = sorted(set(re.findall(r"\[\s*[А-ЯЁA-Z]+\s*\d+\s*\]", out)))
    return out, leftover
