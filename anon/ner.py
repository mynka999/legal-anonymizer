# -*- coding: utf-8 -*-
"""NER на базе Natasha: ФИО, организации. Модели локальные, работают офлайн."""
from __future__ import annotations

import re

from .entities import Entity

# Организации, которые обычно не нужно обезличивать (суды и т.п. нужны для анализа)
SKIP_ORG = re.compile(
    r"(суд|судебн|прокуратур|росреестр|федеральн\w+ служб|казначейств)", re.IGNORECASE
)

# Мусорные PER-спаны: одиночные инициалы и т.п.
MIN_PER_LEN = 4

# три слова с заглавной подряд — кандидат в ФИО для словарной проверки
RX_THREE_WORDS = re.compile(
    r"(?<![\w-])([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?)[ \t]+([А-ЯЁ][а-яё]+)[ \t]+([А-ЯЁ][а-яё]+)(?![\w-])"
)
# коды вида «З-31270» — не организации
RX_CODE = re.compile(r"^[\W\d]*[А-ЯЁA-Z]{1,3}[\s\-–]*\d[\d\s\-/–]*$")


def _grammemes(morph, word: str) -> set:
    out = set()
    for p in morph.parse(word)[:4]:
        out |= set(p.tag.grammemes)
    return out


def _not_an_org(text: str) -> bool:
    """Ложные организации от NER: коды вида «З-31270», строки капслоком без кавычек
    («УЧЕБНЫЙ ДОКУМЕНТ»)."""
    t = text.strip()
    if RX_CODE.match(t):
        return True
    letters = [c for c in t if c.isalpha()]
    if letters and not any(c.islower() for c in letters) and not any(q in t for q in "«\"'"):
        return len(t.split()) >= 2 or len(t) > 6
    return False


class NerEngine:
    """Ленивая обёртка над Natasha: модели грузятся при первом вызове (~5-10 сек)."""

    def __init__(self):
        self._ready = False

    def _load(self):
        from natasha import (
            Segmenter, MorphVocab, NewsEmbedding,
            NewsMorphTagger, NewsNERTagger, NamesExtractor, Doc,
        )
        self._Doc = Doc
        self._segmenter = Segmenter()
        self._morph_vocab = MorphVocab()
        emb = NewsEmbedding()
        self._morph_tagger = NewsMorphTagger(emb)
        self._ner_tagger = NewsNERTagger(emb)
        self._names = NamesExtractor(self._morph_vocab)
        self._ready = True

    def detect(self, text: str) -> list[Entity]:
        if not self._ready:
            self._load()
        doc = self._Doc(text)
        doc.segment(self._segmenter)
        if not doc.tokens:
            return []
        doc.tag_morph(self._morph_tagger)
        doc.tag_ner(self._ner_tagger)

        out: list[Entity] = []
        for span in doc.spans:
            if span.type == "PER":
                if len(span.text) < MIN_PER_LEN:
                    continue
                if "\n" in span.text:
                    # спан через границу строки/ячейки: «Линза-Плюс\nОрлов Д.А.» —
                    # берём только строки, похожие на ФИО (два слова и больше)
                    out.extend(self._split_multiline_per(span))
                    continue
                key = self._person_key(span)
                out.append(Entity("FIO", span.start, span.stop, span.text, key,
                                  norm_text=getattr(span, "normal", "") or span.text))
            elif span.type == "ORG":
                if SKIP_ORG.search(span.text) or _not_an_org(span.text):
                    continue
                try:
                    span.normalize(self._morph_vocab)
                    key = (span.normal or span.text).lower()
                except Exception:
                    key = span.text.lower()
                out.append(Entity("ORG", span.start, span.stop, span.text, key))
            # LOC пропускаем: города/регионы нужны для юр. анализа,
            # адреса ловит регулярка, остальное можно добавить вручную
        out.extend(self._detect_fio_by_grammemes(text, out))
        return self._merge_adjacent_fio(out, text)

    def _split_multiline_per(self, span) -> list[Entity]:
        res = []
        pos = span.start
        for line in span.text.split("\n"):
            stripped = line.strip()
            lead = len(line) - len(line.lstrip())
            if len(stripped) >= MIN_PER_LEN and (len(stripped.split()) >= 2
                                                  or self._looks_like_name(stripped)):
                s = pos + lead
                key = self._key_from_text(stripped) or stripped.lower()
                res.append(Entity("FIO", s, s + len(stripped), stripped, key,
                                  norm_text=stripped))
            pos += len(line) + 1
        return res

    def _looks_like_name(self, word: str) -> bool:
        """Одно слово с заглавной — фамилия или имя по словарю."""
        if not word[:1].isupper() or not word.replace("-", "").isalpha():
            return False
        try:
            morph = getattr(self._morph_vocab, "morph", None) or self._morph_vocab
            g = _grammemes(morph, word)
        except Exception:
            return True  # сомневаемся — закрываем
        return bool(g & {"Surn", "Name"})

    def _detect_fio_by_grammemes(self, text: str, found: list[Entity]) -> list[Entity]:
        """Запасной поиск ФИО по словарю pymorphy2: три слова с заглавной —
        фамилия, имя, отчество в любом из двух порядков. Нейросеть пропускает
        ФИО в ячейках таблиц, где нет контекста предложения."""
        res = []
        try:
            morph = getattr(self._morph_vocab, "morph", None) or self._morph_vocab
        except Exception:
            return res
        busy = [(e.start, e.stop) for e in found if e.type == "FIO"]
        for m in RX_THREE_WORDS.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in busy):
                continue
            words = [m.group(1), m.group(2), m.group(3)]
            tags = [_grammemes(morph, w) for w in words]
            surn_first = "Surn" in tags[0] and "Name" in tags[1] and "Patr" in tags[2]
            name_first = "Name" in tags[0] and "Patr" in tags[1] and "Surn" in tags[2]
            if not (surn_first or name_first):
                continue
            last, first = (words[0], words[1]) if surn_first else (words[2], words[0])
            key = f"{last.lower()}|{first[0].lower()}"
            res.append(Entity("FIO", m.start(), m.end(), m.group(0), key,
                              norm_text=m.group(0)))
        return res

    def _merge_adjacent_fio(self, entities: list[Entity], text: str) -> list[Entity]:
        """NER иногда делит «Иванов И.П.» на два спана — склеиваем соседние ФИО."""
        fio = sorted((e for e in entities if e.type == "FIO"), key=lambda e: e.start)
        other = [e for e in entities if e.type != "FIO"]
        merged: list[Entity] = []
        for e in fio:
            if merged:
                prev = merged[-1]
                gap = text[prev.stop:e.start]
                if gap in ("", " "):  # перенос строки — граница ячейки, не склеиваем
                    mtext = text[prev.start:e.stop]
                    key = (prev.norm_key if "|" in prev.norm_key
                           else e.norm_key if "|" in e.norm_key
                           else self._key_from_text(mtext) or prev.norm_key)
                    norm = f"{prev.norm_text or prev.text} {e.norm_text or e.text}"
                    merged[-1] = Entity("FIO", prev.start, e.stop, mtext, key,
                                        norm_text=norm)
                    continue
            merged.append(e)
        return other + merged

    def _key_from_text(self, fragment: str) -> str | None:
        try:
            m = self._names.find(fragment)
        except Exception:
            return None
        if m and m.fact:
            last = (getattr(m.fact, "last", None) or "").lower()
            first = getattr(m.fact, "first", None) or ""
            if last:
                return f"{last}|{first[:1].lower()}" if first else last
        return None

    def _person_key(self, span) -> str:
        """Ключ группировки: фамилия + первый инициал (лемматизированные)."""
        try:
            span.normalize(self._morph_vocab)
            span.extract_fact(self._names)
        except Exception:
            return span.text.lower()
        fact = getattr(span, "fact", None)
        if fact is not None:
            d = fact.as_dict
            last = (d.get("last") or "").lower()
            first = (d.get("first") or "")
            if last:
                return f"{last}|{first[:1].lower()}" if first else last
        return (span.normal or span.text).lower()


def merge_person_keys(entities: list[Entity]) -> None:
    """Склейка «голая фамилия» -> «фамилия|инициал», если вариант один.

    Пример: «Иванов» без имени получит тот же тег, что «Иванов Иван Петрович»,
    если в документе нет второго Иванова с другим инициалом.
    """
    fio = [e for e in entities if e.type == "FIO"]
    composite = {}  # фамилия -> set(полных ключей 'фамилия|и')
    for e in fio:
        if "|" in e.norm_key:
            composite.setdefault(e.norm_key.split("|")[0], set()).add(e.norm_key)
    for e in fio:
        if "|" not in e.norm_key:
            variants = composite.get(e.norm_key)
            if variants and len(variants) == 1:
                e.norm_key = next(iter(variants))
