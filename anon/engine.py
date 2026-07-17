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
        return resolve_overlaps(entities)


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
        for idx in range(len(data.paragraphs)):
            p_start = data.offsets[idx]
            p_end = p_start + len(data.paragraphs[idx].text)
            if e.start >= p_start and e.stop <= p_end:
                per_para.setdefault(idx, []).append(
                    (e.start - p_start, e.stop - p_start, e.tag)
                )
                break
    for idx, repls in per_para.items():
        _replace_in_paragraph(data.paragraphs[idx], repls)
    return data.document


def _replace_in_paragraph(paragraph, replacements: list[tuple[int, int, str]]):
    """Замена по локальным координатам с сохранением форматирования runs."""
    for start, stop, tag in sorted(replacements, key=lambda r: r[0], reverse=True):
        runs = paragraph.runs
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
    leftover = sorted(set(re.findall(r"\[[А-ЯЁA-Z]+\s*\d+\]", out)))
    return out, leftover
