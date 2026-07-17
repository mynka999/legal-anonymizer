# -*- coding: utf-8 -*-
"""Сценарный тест GUI: анализ файла, отрисовка, исключение сущности."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from anon.gui import App
from test_core import SAMPLE


def main():
    sample_path = os.path.join(os.path.dirname(__file__), "sample.txt")
    with open(sample_path, "w", encoding="utf-8") as f:
        f.write(SAMPLE)

    app = App()
    app._start_analysis([sample_path])

    def check(tries=0):
        if app._busy:
            if tries > 600:
                print("TIMEOUT")
                app.destroy()
                return
            app.after(100, check, tries + 1)
            return
        try:
            rows = app.tree.get_children()
            assert len(rows) >= 8, f"мало строк в панели: {len(rows)}"
            # подсветка в тексте есть
            ent_tags = [t for t in app.text.tag_names() if t.startswith("e_")]
            assert ent_tags, "нет подсветки"
            # исключаем первую сущность
            first = rows[0]
            app.tree.selection_set(first)
            app.toggle_selected()
            fs = app.current
            disabled = [e for e in fs.entities if not e.enabled]
            assert disabled, "исключение не сработало"
            # включаем обратно
            app.tree.selection_set(first)
            app.toggle_selected()
            assert all(e.enabled for e in fs.entities), "возврат не сработал"
            # режим предпросмотра результата
            app.show_result.set(True)
            app._render_text()
            shown = app.text.get("1.0", "end")
            assert "[ФИО1]" in shown and "Иванов" not in shown
            # фильтр типов: выключаем ИНН и телефоны
            from anon.entities import ENTITY_TYPES
            app._set_enabled_types(set(ENTITY_TYPES) - {"INN", "PHONE"})
            assert all(not e.enabled for e in fs.entities if e.type in ("INN", "PHONE"))
            assert all(e.enabled for e in fs.entities if e.type == "FIO")
            app._render_text()
            shown = app.text.get("1.0", "end")
            assert "7707083893" in shown, "ИНН должен остаться как есть"
            assert "[ФИО1]" in shown and "Иванов" not in shown
            # включаем обратно — всё снова заменяется
            app._set_enabled_types(set(ENTITY_TYPES))
            app._render_text()
            shown = app.text.get("1.0", "end")
            assert "[ИНН1]" in shown and "7707083893" not in shown
            print("GUI scripted: ok")
        except Exception as e:
            import traceback
            traceback.print_exc()
            print("GUI scripted: FAIL", e)
        finally:
            app.destroy()

    app.after(200, check)
    app.mainloop()


if __name__ == "__main__":
    main()
