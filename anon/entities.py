# -*- coding: utf-8 -*-
"""Модель сущностей и реестр тегов."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime


# Типы сущностей: код -> русская метка для тега [МЕТКА1]
ENTITY_TYPES = {
    "FIO": "ФИО",
    "ORG": "ОРГ",
    "ADDR": "АДРЕС",
    "INN": "ИНН",
    "OGRN": "ОГРН",
    "SNILS": "СНИЛС",
    "PASSPORT": "ПАСПОРТ",
    "ACCOUNT": "СЧЕТ",
    "BIK": "БИК",
    "KPP": "КПП",
    "PHONE": "ТЕЛЕФОН",
    "EMAIL": "EMAIL",
    "OTHER": "ДАННЫЕ",
}

LABEL_TO_TYPE = {v: k for k, v in ENTITY_TYPES.items()}

# Типы для диалога «Какие данные обезличивать» (OTHER не показываем — только ручной)
SETTING_TYPES = [
    ("FIO", "ФИО"),
    ("ORG", "Организации"),
    ("ADDR", "Адреса"),
    ("INN", "ИНН"),
    ("OGRN", "ОГРН"),
    ("SNILS", "СНИЛС"),
    ("PASSPORT", "Паспорта"),
    ("ACCOUNT", "Счета"),
    ("BIK", "БИК"),
    ("KPP", "КПП"),
    ("PHONE", "Телефоны"),
    ("EMAIL", "Email"),
]

# Порядок и подписи для меню ручного добавления
MANUAL_TYPES = [
    ("FIO", "ФИО"),
    ("ORG", "Организация"),
    ("ADDR", "Адрес"),
    ("INN", "ИНН"),
    ("OGRN", "ОГРН"),
    ("SNILS", "СНИЛС"),
    ("PASSPORT", "Паспорт"),
    ("ACCOUNT", "Счёт"),
    ("PHONE", "Телефон"),
    ("EMAIL", "Email"),
    ("OTHER", "Другое (перс. данные)"),
]


@dataclass
class Entity:
    """Одно вхождение сущности в тексте документа."""
    type: str            # код из ENTITY_TYPES
    start: int
    stop: int
    text: str
    norm_key: str        # ключ группировки (одинаковый у всех форм одной сущности)
    source: str = "auto"  # auto | manual
    enabled: bool = True
    tag: str = ""        # присвоенный тег вида [ФИО1]
    norm_text: str = ""  # нормализованная форма (именительный падеж), если известна

    def overlaps(self, other: "Entity") -> bool:
        return self.start < other.stop and other.start < self.stop


class TagRegistry:
    """Реестр тегов, общий для всех файлов пакета: (type, norm_key) -> [ФИО1]."""

    def __init__(self):
        self._by_key: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}
        # tag -> {"type": метка, "canonical": исходное значение, "forms": set}
        self.records: dict[str, dict] = {}

    def assign(self, entity: Entity) -> str:
        key = (entity.type, entity.norm_key)
        best = entity.norm_text or entity.text
        tag = self._by_key.get(key)
        if tag is None:
            label = ENTITY_TYPES[entity.type]
            self._counters[label] = self._counters.get(label, 0) + 1
            tag = f"[{label}{self._counters[label]}]"
            self._by_key[key] = tag
            self.records[tag] = {
                "type": label,
                "canonical": best,
                "forms": set(),
            }
        rec = self.records[tag]
        rec["forms"].add(entity.text)
        # канонической считаем самую длинную нормализованную форму
        # (обычно полное ФИО в именительном падеже / полное название)
        if len(best) > len(rec["canonical"]):
            rec["canonical"] = best
        entity.tag = tag
        return tag

    def to_mapping(self, files: list[str] | None = None) -> dict:
        return {
            "version": 1,
            "created": datetime.now().isoformat(timespec="seconds"),
            "files": files or [],
            "tags": {
                tag: {
                    "type": rec["type"],
                    "canonical": rec["canonical"],
                    "forms": sorted(rec["forms"]),
                }
                for tag, rec in self.records.items()
            },
        }

    def save(self, path: str, files: list[str] | None = None) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_mapping(files), f, ensure_ascii=False, indent=2)


def load_mapping(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if "tags" not in data:
        raise ValueError("Файл не похож на файл соответствий: нет раздела 'tags'")
    return data
