# -*- coding: utf-8 -*-
"""Регулярные выражения для структурированных реквизитов с проверкой контрольных сумм."""
from __future__ import annotations

import re

from .entities import Entity


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


# ---------- контрольные суммы ----------

def valid_inn(inn: str) -> bool:
    if not inn.isdigit():
        return False
    if len(inn) == 10:
        coef = [2, 4, 10, 3, 5, 9, 4, 6, 8]
        n = sum(int(d) * c for d, c in zip(inn, coef)) % 11 % 10
        return n == int(inn[9])
    if len(inn) == 12:
        coef1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        coef2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8]
        n1 = sum(int(d) * c for d, c in zip(inn, coef1)) % 11 % 10
        n2 = sum(int(d) * c for d, c in zip(inn, coef2)) % 11 % 10
        return n1 == int(inn[10]) and n2 == int(inn[11])
    return False


def valid_ogrn(ogrn: str) -> bool:
    if not ogrn.isdigit():
        return False
    if len(ogrn) == 13:
        return int(ogrn[:12]) % 11 % 10 == int(ogrn[12])
    if len(ogrn) == 15:  # ОГРНИП
        return int(ogrn[:14]) % 13 % 10 == int(ogrn[14])
    return False


def valid_snils(snils: str) -> bool:
    d = _digits(snils)
    if len(d) != 11:
        return False
    num, check = d[:9], int(d[9:])
    s = sum(int(n) * (9 - i) for i, n in enumerate(num))
    s = s % 101
    if s == 100:
        s = 0
    return s == check


# ---------- детекторы ----------
# Каждый детектор: (text) -> list[Entity]

RX_INN = re.compile(r"(?<!\d)(\d{12}|\d{10})(?!\d)")
RX_OGRN = re.compile(r"(?<!\d)(\d{15}|\d{13})(?!\d)")
RX_SNILS = re.compile(r"(?<!\d)\d{3}[- ]\d{3}[- ]\d{3}[- ]?\d{2}(?!\d)")
RX_ACCOUNT = re.compile(r"(?<!\d)[34]0\d{18}(?!\d)")
RX_BIK = re.compile(r"(?<!\d)04\d{7}(?!\d)")
RX_KPP = re.compile(r"(?<!\d)\d{4}[0-9A-Z]{2}\d{3}(?!\d)")
RX_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
RX_PHONE = re.compile(
    r"(?<![\d\w])(?:\+7|8)[\s\-()]{0,3}\d{3}[\s\-()]{0,3}\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"
)
# паспорт: «45 04 123456», «4504 № 123456» — только рядом со словом-контекстом
RX_PASSPORT = re.compile(r"(?<!\d)(\d{2}\s?\d{2})\s?(?:№|N|n)?\s?(\d{6})(?!\d)")
PASSPORT_CTX = re.compile(r"(паспорт|серия|серии|удостоверение личности)", re.IGNORECASE)
KPP_CTX = re.compile(r"КПП", re.IGNORECASE)
BIK_CTX = re.compile(r"БИК", re.IGNORECASE)

# адрес: «г. Москва, ул. Ленина, д. 5, кв. 12» и вариации; индекс опционален
RX_ADDR = re.compile(
    r"(?:\d{6},\s*)?"                                             # индекс
    r"(?:(?i:г|гор|город|с|село|пос|п|пгт|д|дер|деревня)\.?\s+[А-ЯЁ][\w\-]+(?:[ \-][А-ЯЁ][\w\-]+)?,?\s+)?"  # нас. пункт
    r"(?i:ул|улица|пр-т|пр|проспект|пер|переулок|б-р|бульвар|ш|шоссе|наб|набережная|пл|площадь|проезд|тупик|мкр|микрорайон|квартал|линия)"
    r"\.?\s+[«»\"А-ЯЁа-яё0-9][\w\s\-«»\".]{0,40}?,?\s+"
    # «ул. Садовая, 12» — номер дома без «д.» тоже адрес
    r"(?:(?i:д|дом|вл|владение|стр|строение|корп|корпус)\.?\s*)?\d+[а-яА-Я]?(?![\d\w])"
    r"(?:\s*[,/]?\s*(?:корпус|корп|строение|стр|литера|лит|к)(?=[.\s]*[\dА-ЯA-Z])\.?\s*[\w\d]+)?"
    r"(?:\s*,?\s*(?:кв|квартира|оф|офис|пом|помещение|комн|комната)\.?\s*\d+[а-яА-Я]?)?",
    re.UNICODE,
)

# судебные дела НЕ обезличиваем, но должны уметь их распознать,
# чтобы номер дела не был ошибочно принят за телефон/счёт
RX_CASE = re.compile(r"(?:№\s*)?[АA]\d{1,3}-\d{1,7}/\d{2,4}(?:[-\w/]*)?")


def _ctx_before(text: str, start: int, rx: re.Pattern, window: int = 40) -> bool:
    return bool(rx.search(text[max(0, start - window):start]))


def detect_structured(text: str) -> list[Entity]:
    """Все регулярные детекторы. Возвращает список без разрешения пересечений."""
    out: list[Entity] = []

    # зоны номеров дел — исключаем оттуда цифровые совпадения
    case_zones = [(m.start(), m.end()) for m in RX_CASE.finditer(text)]

    def in_case(a: int, b: int) -> bool:
        return any(a < z2 and z1 < b for z1, z2 in case_zones)

    def add(etype: str, m_start: int, m_stop: int, value: str, key: str | None = None):
        if in_case(m_start, m_stop):
            return
        out.append(Entity(etype, m_start, m_stop, value, key or _digits(value) or value.lower()))

    for m in RX_SNILS.finditer(text):
        if valid_snils(m.group(0)):
            add("SNILS", m.start(), m.end(), m.group(0))

    for m in RX_ACCOUNT.finditer(text):
        add("ACCOUNT", m.start(), m.end(), m.group(0))

    for m in RX_OGRN.finditer(text):
        if valid_ogrn(m.group(0)):
            add("OGRN", m.start(), m.end(), m.group(0))

    for m in RX_INN.finditer(text):
        if valid_inn(m.group(0)):
            add("INN", m.start(), m.end(), m.group(0))

    for m in RX_BIK.finditer(text):
        if _ctx_before(text, m.start(), BIK_CTX):
            add("BIK", m.start(), m.end(), m.group(0))

    for m in RX_KPP.finditer(text):
        if m.group(0).isdigit() and _ctx_before(text, m.start(), KPP_CTX, 20):
            add("KPP", m.start(), m.end(), m.group(0))

    for m in RX_PHONE.finditer(text):
        d = _digits(m.group(0))
        add("PHONE", m.start(), m.end(), m.group(0), key=d[-10:])

    for m in RX_EMAIL.finditer(text):
        add("EMAIL", m.start(), m.end(), m.group(0), key=m.group(0).lower())

    for m in RX_PASSPORT.finditer(text):
        if _ctx_before(text, m.start(), PASSPORT_CTX, 60):
            add("PASSPORT", m.start(), m.end(), m.group(0))

    for m in RX_ADDR.finditer(text):
        add("ADDR", m.start(), m.end(), m.group(0).strip().rstrip(","),
            key=re.sub(r"[\s.,]+", "", m.group(0)).lower())

    return out


# организации по орг-правовой форме с кавычками:  ООО «Ромашка», АО "Вектор Плюс"
RX_ORG = re.compile(
    r"\b(ООО|ОАО|ЗАО|ПАО|АО|НКО|АНО|НАО|МКК|МФК|КПК|ФГУП|ГУП|МУП|ТСЖ|ТСН|СНТ|ЖСК|ИП)\s*"
    r"[«\"']((?:[^»«\"'\n]|«[^»\n]{0,60}»){1,80})[»\"']"  # допускаем вложенные «…»
)

# название в кавычках после слова-подсказки: салон «Оптика на Садовой», компания «Вега».
# Тег ставится на само название, кавычки остаются в тексте
RX_ORG_CTX = re.compile(
    r"(?i:салон\w*|магазин\w*|оптик\w*|компани\w*|фирм\w*|организаци\w*|сет[ьи]\w*|"
    r"клиник\w*|партн[её]р\w*|поставщик\w*|покупател\w*|контрагент\w*|завод\w*|"
    r"предприяти\w*|группа|холдинг\w*|бренд\w*)\s+[«\"]([^»\"\n«]{2,80})[»\"]"
)


def detect_orgs_regex(text: str) -> list[Entity]:
    out = []
    for m in RX_ORG.finditer(text):
        core = m.group(2).strip().lower()
        out.append(Entity("ORG", m.start(), m.end(), m.group(0), norm_key=core))
    for m in RX_ORG_CTX.finditer(text):
        name = m.group(1).strip()
        if not name[:1].isupper():
            continue
        s = m.start(1) + (len(m.group(1)) - len(m.group(1).lstrip()))
        out.append(Entity("ORG", s, s + len(name), name, norm_key=name.lower()))
    return out
