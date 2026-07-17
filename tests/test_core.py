# -*- coding: utf-8 -*-
"""End-to-end тест ядра: детекция, замена, docx, восстановление."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from anon import engine, readers, writers
from anon.entities import TagRegistry
from anon.detectors import valid_inn, valid_ogrn, valid_snils

SAMPLE = """АРБИТРАЖНЫЙ СУД ГОРОДА МОСКВЫ
Дело № А40-12345/2024

ИСКОВОЕ ЗАЯВЛЕНИЕ

Истец: Иванов Иван Петрович, паспорт серия 45 04 123456,
СНИЛС 112-233-445 95, проживающий по адресу: г. Москва, ул. Ленина, д. 5, кв. 12,
тел. +7 (916) 123-45-67, email: ivanov.ip@example.com.

Ответчик: ООО «Ромашка», ИНН 7707083893, ОГРН 1027700132195,
КПП 773601001, р/с 40702810900000005555, БИК 044525225.

Иванов И.П. заключил с ООО «Ромашка» договор поставки. Ответчик обязательства
не исполнил, в связи с чем Иванову Ивану Петровичу причинены убытки.
Представитель истца — Сидорова Анна Викторовна (ИНН 500100732259).

Прошу взыскать с ООО «Ромашка» в пользу Иванова И.П. 1 000 000 рублей.
"""


def banner(s):
    print("\n" + "=" * 20, s, "=" * 20)


def main():
    assert valid_inn("7707083893") and valid_inn("500100732259")
    assert valid_ogrn("1027700132195")
    assert valid_snils("112-233-445 95")
    print("Контрольные суммы: ok")

    analyzer = engine.Analyzer()
    entities = analyzer.detect(SAMPLE)
    banner("Найденные сущности")
    for e in entities:
        print(f"  {e.type:9} {e.text!r:55} key={e.norm_key}")

    registry = TagRegistry()
    engine.apply_tags(entities, registry)
    anon_text = engine.anonymize_text(SAMPLE, entities)
    banner("Обезличенный текст")
    print(anon_text)

    # проверки
    assert "А40-12345/2024" in anon_text, "номер дела должен сохраниться"
    assert "АРБИТРАЖНЫЙ СУД" in anon_text.upper(), "суд не обезличиваем"
    for pii in ("Иванов", "7707083893", "1027700132195", "112-233-445",
                "40702810900000005555", "ivanov.ip@example.com", "123-45-67",
                "Сидорова", "Ромашка", "45 04 123456", "500100732259",
                "ул. Ленина"):
        assert pii not in anon_text, f"НЕ ЗАМЕНЕНО: {pii}"
    # консистентность: Иванов везде один тег
    fio_tags = {e.tag for e in entities if e.type == "FIO" and "иванов" in e.norm_key}
    assert len(fio_tags) == 1, f"Иванов получил разные теги: {fio_tags}"
    print("\nПроверки замены: ok; тег Иванова:", fio_tags)

    # round-trip
    mapping = registry.to_mapping()
    restored, leftover = engine.deanonymize_text(anon_text, mapping)
    assert not leftover, f"остались теги: {leftover}"
    assert "Иванов Иван Петрович" in restored
    assert "ООО «Ромашка»" in restored
    print("Восстановление: ok")

    # docx round-trip с форматированием
    banner("docx")
    import docx
    d = docx.Document()
    p = d.add_paragraph()
    p.add_run("Истец ")
    r = p.add_run("Иванов Иван Петрович")
    r.bold = True
    p.add_run(" предъявил иск к ")
    r2 = p.add_run("ООО «Ромашка»")
    r2.italic = True
    p.add_run(", ИНН 7707083893.")
    table = d.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "СНИЛС"
    table.rows[0].cells[1].text = "112-233-445 95"
    src = os.path.join(os.path.dirname(__file__), "sample.docx")
    d.save(src)

    loaded = readers.load(src)
    ents = analyzer.detect(loaded.text)
    reg2 = TagRegistry()
    engine.apply_tags(ents, reg2)
    out = os.path.join(os.path.dirname(__file__), "sample.anon.docx")
    writers.save_anonymized(loaded, ents, out)

    check = readers.load(out)
    print(check.text)
    assert "Иванов" not in check.text and "Ромашка" not in check.text
    assert "7707083893" not in check.text and "112-233-445" not in check.text
    # форматирование сохранилось: жирный run содержит тег ФИО
    d2 = docx.Document(out)
    bold_runs = [r.text for p2 in d2.paragraphs for r in p2.runs if r.bold]
    assert any("[ФИО" in t for t in bold_runs), f"жирный тег не найден: {bold_runs}"
    print("docx: ok (форматирование сохранено)")

    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


if __name__ == "__main__":
    main()
