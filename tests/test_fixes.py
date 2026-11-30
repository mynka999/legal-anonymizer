# -*- coding: utf-8 -*-
"""Тест исправлений 1.1.0 (испытание 30.11): колонтитулы, адреса, организации,
ФИО в таблицах, гиперссылки, свойства пакета docx, восстановление.

Все данные учебные и вымышленные, в том числе tests/uchebnoe-pismo.docx.
"""
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import docx
import docx.opc.constants as C
from docx.oxml.shared import OxmlElement, qn

from anon import detectors, engine, readers, writers
from anon.entities import Entity, TagRegistry

HERE = os.path.dirname(os.path.abspath(__file__))
passed = 0


def check(name, cond, info=""):
    global passed
    assert cond, f"{name}: {info}"
    passed += 1
    print("ok", name)


def banner(s):
    print("\n" + "=" * 20, s, "=" * 20)


def add_hyperlink(paragraph, target, shown):
    """Внешняя гиперссылка: адрес в связях части, текст в w:hyperlink."""
    r_id = paragraph.part.relate_to(target, C.RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), r_id)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = shown
    r.append(t)
    h.append(r)
    paragraph._p.append(h)


def package_bytes(path):
    with zipfile.ZipFile(path) as z:
        return b"".join(z.read(n) for n in z.namelist())


def main():
    tmp = tempfile.mkdtemp()

    banner("docx без колонтитулов")
    p = os.path.join(tmp, "bez-kolontitulov.docx")
    d = docx.Document()
    d.add_paragraph("Иванов Иван Петрович, телефон +7 900 111-22-33")
    d.save(p)
    loaded = readers.load(p)
    check("docx без колонтитулов", "Иванов" in loaded.text)

    banner("Адреса")
    ents = detectors.detect_structured("Адрес: г. Тверь, ул. Садовая, 12. Склад: Ул. Ленина, д. 5")
    addrs = [e.text for e in ents if e.type == "ADDR"]
    check("адрес без «д.»", any("Садовая, 12" in a for a in addrs), addrs)
    check("адрес с заглавной Ул.", any("Ленина" in a for a in addrs), addrs)

    banner("Организации")
    orgs = [e.text for e in detectors.detect_orgs_regex(
        "управляющая салоном «Оптика на Садовой»; ООО «Торговый дом «Альфа»»")]
    check("салон «…»", "Оптика на Садовой" in orgs, orgs)
    check("вложенные кавычки", any("Торговый дом «Альфа»" in o for o in orgs), orgs)

    banner("Учебный документ")
    loaded = readers.load(os.path.join(HERE, "uchebnoe-pismo.docx"))
    analyzer = engine.Analyzer()
    ents = analyzer.detect(loaded.text)
    texts = {(e.type, e.text) for e in ents}
    for t, x in sorted(texts):
        print(f"  {t:9} {x!r}")
    for fio in ("Марина Петровна Климова", "Климова Марина Петровна",
                "Белова Елена Николаевна", "Орлов Дмитрий Андреевич"):
        check("ФИО " + fio, ("FIO", fio) in texts, texts)
    check("адрес", any(t == "ADDR" and "Садовая, 12" in x for t, x in texts), texts)
    check("оптика", ("ORG", "Оптика на Садовой") in texts, texts)
    for bad in ("З-31270", "УЧЕБНЫЙ ДОКУМЕНТ"):
        check("нет ложной организации " + bad,
              not any(bad in x and t == "ORG" for t, x in texts), texts)
    check("нет ФИО через перенос строки",
          not any(t == "FIO" and "\n" in x for t, x in texts), texts)

    # замена в docx: ничего из найденного не осталось открытым
    registry = TagRegistry()
    engine.apply_tags(ents, registry)
    out = os.path.join(tmp, "res.anon.docx")
    leaks = writers.save_anonymized(loaded, ents, out)
    check("нет утечек после замены", not leaks, leaks)
    again = readers.load(out).text
    for e in ents:
        if e.enabled and e.tag:
            check("закрыто: " + e.text, e.text not in again)
    check("свойства файла очищены", docx.Document(out).core_properties.author == "")

    # восстановление
    mapping = registry.to_mapping([out])
    _, leftover = engine.deanonymize_text(engine.anonymize_text(loaded.text, ents), mapping)
    check("восстановление без остатков", not leftover, leftover)
    check("путь восстановленного файла",
          writers.restored_output_path("/x/doc.anon.docx") == "/x/doc.restored.docx")

    banner("Гиперссылка и ФИО через два абзаца")
    d = docx.Document()
    d.core_properties.author = "Петров П.П."
    add_hyperlink(d.add_paragraph("Почта: "), "mailto:x@example.org", "x@example.org")
    d.add_paragraph("Петров")
    d.add_paragraph("Пётр Петрович, конец")
    p2 = os.path.join(tmp, "link.docx")
    d.save(p2)
    ld = readers.load(p2)
    es = [e for e in detectors.detect_structured(ld.text) if e.type == "EMAIL"]
    i = ld.text.index("Петров\n")
    es.append(Entity("FIO", i, i + len("Петров\nПётр Петрович"),
                     "Петров\nПётр Петрович", "петров|п"))
    engine.apply_tags(es, TagRegistry())
    out2 = os.path.join(tmp, "link.anon.docx")
    leaks2 = writers.save_anonymized(ld, es, out2)
    txt2 = readers.load(out2).text
    check("почта в гиперссылке закрыта",
          "x@example.org" not in txt2 and not leaks2, (txt2, leaks2))
    check("адрес ссылки удалён из пакета", b"x@example.org" not in package_bytes(out2))
    check("ФИО через два абзаца закрыто",
          "Петров" not in txt2 and "Пётр" not in txt2, txt2)

    banner("Адрес ссылки в URL-кодировке")
    d = docx.Document()
    add_hyperlink(d.add_paragraph("Пишите: "), "mailto:y%25252540example.org", "y@example.org")
    p3 = os.path.join(tmp, "enc.docx")
    d.save(p3)
    ld = readers.load(p3)
    es = [e for e in detectors.detect_structured(ld.text) if e.type == "EMAIL"]
    engine.apply_tags(es, TagRegistry())
    out3 = os.path.join(tmp, "enc.anon.docx")
    leaks3 = writers.save_anonymized(ld, es, out3)
    check("адрес в URL-кодировке удалён",
          b"y%25252540example" not in package_bytes(out3) and not leaks3, leaks3)


    banner("Режим правок, объединённые ячейки, сноски")
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    d = docx.Document()
    par = d.add_paragraph("Договор подписал ")
    par._p.append(parse_xml(
        f'<w:ins {nsdecls("w")} w:id="1" w:author="Сидоров С.С." w:date="2026-11-30T00:00:00Z">'
        '<w:r><w:t>Сидоров Сергей Семёнович</w:t></w:r></w:ins>'))
    par._p.append(parse_xml(
        f'<w:del {nsdecls("w")} w:id="2" w:author="Сидоров С.С." w:date="2026-11-30T00:00:00Z">'
        '<w:r><w:delText>Кузнецов Кирилл Игоревич</w:delText></w:r></w:del>'))
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).merge(t.cell(1, 0)).text = "Ответственный"
    t.cell(0, 1).text = "Петрова Анна Викторовна"
    t.cell(1, 1).text = "Морозова Ольга Ивановна"
    p4 = os.path.join(tmp, "rev.docx")
    d.save(p4)
    ld = readers.load(p4)
    check("вставленный текст прочитан", "Сидоров Сергей Семёнович" in ld.text, ld.text)
    check("удалённый текст не читается и не остаётся", "Кузнецов" not in ld.text, ld.text)
    check("объединённая ячейка один раз", ld.text.count("Ответственный") == 1, ld.text)
    check("обе ячейки второго столбца прочитаны",
          "Петрова Анна Викторовна" in ld.text and "Морозова Ольга Ивановна" in ld.text, ld.text)
    es = engine.Analyzer().detect(ld.text)
    engine.apply_tags(es, TagRegistry())
    out4 = os.path.join(tmp, "rev.anon.docx")
    leaks4 = writers.save_anonymized(ld, es, out4)
    blob = package_bytes(out4).decode("utf-8", "replace")
    for name in ("Сидоров Сергей", "Кузнецов", "Петрова", "Морозова", "Сидоров С.С."):
        check("в пакете нет: " + name, name not in blob, leaks4)

    print(f"\nПроверок: {passed}\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


if __name__ == "__main__":
    main()
