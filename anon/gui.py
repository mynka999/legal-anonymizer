# -*- coding: utf-8 -*-
"""Окно анонимизатора: предпросмотр с подсветкой, ручная корректировка, восстановление."""
from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
import traceback
from dataclasses import dataclass, field
from tkinter import filedialog, messagebox, ttk

from . import config, engine, readers, writers
from .entities import (ENTITY_TYPES, MANUAL_TYPES, SETTING_TYPES, Entity,
                       TagRegistry, load_mapping)

APP_TITLE = "Анонимизатор юридических документов"

# цвета подсветки по типам
COLORS = {
    "FIO": "#ffd6d6", "ORG": "#d6e4ff", "ADDR": "#d9f2d9",
    "INN": "#fff2c2", "OGRN": "#fff2c2", "KPP": "#fff2c2", "BIK": "#fff2c2",
    "SNILS": "#ffe0f0", "PASSPORT": "#ffcfa8", "ACCOUNT": "#e2d6ff",
    "PHONE": "#c9f0f0", "EMAIL": "#c9f0f0", "OTHER": "#e0e0e0",
}
DISABLED_COLOR = "#f0f0f0"


@dataclass
class FileState:
    path: str
    loaded: readers.LoadedDoc | None = None
    entities: list = field(default_factory=list)
    error: str = ""


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1250x820")
        self.minsize(950, 600)

        self.analyzer = engine.Analyzer()
        self.registry = TagRegistry()
        self.files: list[FileState] = []
        self.current: FileState | None = None
        self.batch_folder: str | None = None
        self.show_result = tk.BooleanVar(value=False)
        self._busy = False
        saved = config.load_settings().get("enabled_types")
        self.enabled_types: set = (set(saved) & set(ENTITY_TYPES)) if saved \
            else set(ENTITY_TYPES)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.tab_anon = ttk.Frame(nb)
        self.tab_restore = ttk.Frame(nb)
        nb.add(self.tab_anon, text="  Обезличивание  ")
        nb.add(self.tab_restore, text="  Восстановление  ")

        self._build_anon_tab()
        self._build_restore_tab()

        self.status = tk.StringVar(value="Откройте файл или папку для обработки")
        bar = ttk.Frame(self)
        bar.pack(fill="x", side="bottom")
        ttk.Label(bar, textvariable=self.status, padding=(8, 3)).pack(side="left")
        self.progress = ttk.Progressbar(bar, length=180, mode="determinate")

    # ---------------- вкладка «Обезличивание» ----------------

    def _build_anon_tab(self):
        top = ttk.Frame(self.tab_anon, padding=(8, 6))
        top.pack(fill="x")
        self.btn_file = ttk.Button(top, text="Открыть файл…", command=self.open_file)
        self.btn_file.pack(side="left")
        self.btn_folder = ttk.Button(top, text="Открыть папку…", command=self.open_folder)
        self.btn_folder.pack(side="left", padx=(6, 0))
        ttk.Button(top, text="Типы данных…",
                   command=self.open_type_settings).pack(side="left", padx=(6, 0))
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=10)
        self.btn_save = ttk.Button(top, text="Сохранить результат…",
                                   command=self.save_results, state="disabled")
        self.btn_save.pack(side="left")
        ttk.Checkbutton(top, text="Показать результат замены",
                        variable=self.show_result,
                        command=self._render_text).pack(side="left", padx=14)

        paned = ttk.PanedWindow(self.tab_anon, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        # список файлов
        left = ttk.Frame(paned)
        ttk.Label(left, text="Файлы").pack(anchor="w")
        self.file_list = tk.Listbox(left, exportselection=False)
        self.file_list.pack(fill="both", expand=True)
        self.file_list.bind("<<ListboxSelect>>", self._on_file_select)
        paned.add(left, weight=1)

        # текст с подсветкой
        center = ttk.Frame(paned)
        self.text = tk.Text(center, wrap="word", font=("Segoe UI", 10),
                            undo=False, state="disabled")
        ys = ttk.Scrollbar(center, command=self.text.yview)
        self.text.configure(yscrollcommand=ys.set)
        self.text.pack(side="left", fill="both", expand=True)
        ys.pack(side="right", fill="y")
        paned.add(center, weight=5)

        # панель сущностей
        right = ttk.Frame(paned)
        ttk.Label(right, text="Найденные данные").pack(anchor="w")
        cols = ("tag", "type", "value", "n")
        self.tree = ttk.Treeview(right, columns=cols, show="headings", selectmode="browse")
        for col, title, w in (("tag", "Тег", 80), ("type", "Тип", 70),
                              ("value", "Значение", 190), ("n", "×", 30)):
            self.tree.heading(col, text=title)
            self.tree.column(col, width=w, stretch=(col == "value"))
        self.tree.tag_configure("off", foreground="#999999")
        tys = ttk.Scrollbar(right, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tys.set)
        self.tree.pack(side="top", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda e: self.toggle_selected())

        ctrl = ttk.Frame(right, padding=(0, 6))
        ctrl.pack(fill="x", side="bottom")
        ttk.Button(ctrl, text="Исключить / вернуть",
                   command=self.toggle_selected).pack(fill="x")
        ttk.Separator(ctrl).pack(fill="x", pady=6)
        ttk.Label(ctrl, text="Пропущенное: выделите текст, выберите тип:").pack(anchor="w")
        row = ttk.Frame(ctrl)
        row.pack(fill="x", pady=(3, 0))
        self.manual_type = ttk.Combobox(
            row, state="readonly", width=22,
            values=[label for _, label in MANUAL_TYPES])
        self.manual_type.current(0)
        self.manual_type.pack(side="left")
        ttk.Button(row, text="Добавить", command=self.add_manual).pack(side="left", padx=4)
        paned.add(right, weight=3)

    # ---------------- открытие и анализ ----------------

    def open_file(self):
        if self._busy:
            return
        path = filedialog.askopenfilename(
            title="Документ для обезличивания",
            filetypes=[("Документы", "*.docx *.pdf *.txt *.md"), ("Все файлы", "*.*")])
        if path:
            self.batch_folder = None
            self._start_analysis([path])

    def open_folder(self):
        if self._busy:
            return
        folder = filedialog.askdirectory(title="Папка с документами")
        if not folder:
            return
        paths = readers.collect_files(folder)
        if not paths:
            messagebox.showwarning(APP_TITLE, "В папке нет файлов docx/pdf/txt/md")
            return
        self.batch_folder = folder
        self._start_analysis(paths)

    def _start_analysis(self, paths: list[str]):
        self.files = [FileState(p) for p in paths]
        self.registry = TagRegistry()
        self.current = None
        self.file_list.delete(0, "end")
        for p in paths:
            self.file_list.insert("end", os.path.basename(p))
        self._set_busy(True)
        self.progress.configure(maximum=len(paths), value=0)
        self.progress.pack(side="right", padx=8, pady=2)
        self.status.set("Загрузка моделей и анализ… (первый запуск занимает ~10 сек)")
        # фоновый поток не трогает окно: кладёт события в очередь, а окно забирает
        # их само (вызовы after() из чужого потока в Tk 9 теряются — анализ «висел»)
        self._events = queue.Queue()
        threading.Thread(target=self._analyze_worker, daemon=True).start()
        self.after(100, self._poll_events)

    def _analyze_worker(self):
        for i, fs in enumerate(self.files):
            try:
                fs.loaded = readers.load(fs.path)
                fs.entities = self.analyzer.detect(fs.loaded.text)
            except Exception as e:
                fs.error = str(e)
                traceback.print_exc()
            self._events.put(("file", i))
        self._events.put(("done", None))

    def _poll_events(self):
        try:
            while True:
                kind, arg = self._events.get_nowait()
                if kind == "file":
                    self._on_file_done(arg)
                else:
                    self._on_analysis_done()
                    return
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _on_file_done(self, i: int):
        self.progress.configure(value=i + 1)
        fs = self.files[i]
        name = os.path.basename(fs.path)
        if fs.error:
            self.file_list.delete(i)
            self.file_list.insert(i, f"⚠ {name}")
        self.status.set(f"Обработано {i + 1} из {len(self.files)}: {name}")

    def _on_analysis_done(self):
        # теги присваиваются в порядке файлов — общий реестр на весь пакет
        for fs in self.files:
            engine.apply_tags(fs.entities, self.registry)
            for e in fs.entities:
                e.enabled = e.type in self.enabled_types
        self._set_busy(False)
        self.progress.pack_forget()
        errors = [fs for fs in self.files if fs.error]
        total = sum(len(fs.entities) for fs in self.files)
        self.status.set(
            f"Готово: файлов {len(self.files) - len(errors)}, найдено сущностей {total}. "
            "Проверьте подсветку перед сохранением.")
        if errors:
            messagebox.showwarning(APP_TITLE, "Не удалось обработать:\n\n" + "\n".join(
                f"{os.path.basename(fs.path)}: {fs.error}" for fs in errors))
        self.btn_save.configure(state="normal")
        self.file_list.selection_set(0)
        self._on_file_select()

    def _set_busy(self, busy: bool):
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.btn_file.configure(state=state)
        self.btn_folder.configure(state=state)
        if busy:
            self.btn_save.configure(state="disabled")

    # ---------------- отрисовка ----------------

    def _on_file_select(self, event=None):
        sel = self.file_list.curselection()
        if not sel:
            return
        self.current = self.files[sel[0]]
        self._render_text()
        self._render_tree()

    def _render_text(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for t in self.text.tag_names():
            if t.startswith("e_") or t in COLORS or t == "disabled_ent":
                self.text.tag_delete(t)
        fs = self.current
        if fs is None or fs.loaded is None:
            if fs and fs.error:
                self.text.insert("1.0", f"Ошибка: {fs.error}")
            self.text.configure(state="disabled")
            return

        if self.show_result.get():
            self.text.insert("1.0", engine.anonymize_text(fs.loaded.text, fs.entities))
        else:
            self.text.insert("1.0", fs.loaded.text)
            for i, e in enumerate(fs.entities):
                tag = f"e_{i}"
                start = f"1.0 + {e.start} chars"
                stop = f"1.0 + {e.stop} chars"
                self.text.tag_add(tag, start, stop)
                if e.enabled:
                    self.text.tag_configure(tag, background=COLORS.get(e.type, "#eeeeee"))
                else:
                    self.text.tag_configure(tag, background=DISABLED_COLOR,
                                            overstrike=True, foreground="#888888")
                self.text.tag_bind(tag, "<Button-1>",
                                   lambda ev, ent=e: self._select_in_tree(ent))
        self.text.configure(state="disabled")

    def _render_tree(self):
        self.tree.delete(*self.tree.get_children())
        fs = self.current
        if fs is None:
            return
        groups: dict[str, list[Entity]] = {}
        for e in fs.entities:
            groups.setdefault(e.tag or "?", []).append(e)
        for tag, ents in groups.items():
            e0 = ents[0]
            label = ENTITY_TYPES.get(e0.type, e0.type)
            row_tags = () if e0.enabled else ("off",)
            self.tree.insert("", "end", iid=tag, tags=row_tags, values=(
                tag if e0.enabled else "—",
                label, e0.text[:60], len(ents)))

    def _select_in_tree(self, entity: Entity):
        if entity.tag and self.tree.exists(entity.tag):
            self.tree.selection_set(entity.tag)
            self.tree.see(entity.tag)

    def _on_tree_select(self, event=None):
        sel = self.tree.selection()
        if not sel or self.current is None or self.show_result.get():
            return
        tag = sel[0]
        for i, e in enumerate(self.current.entities):
            if e.tag == tag:
                self.text.see(f"1.0 + {e.start} chars")
                break

    # ---------------- настройка типов ----------------

    def open_type_settings(self):
        dlg = tk.Toplevel(self)
        dlg.title("Какие данные обезличивать")
        dlg.transient(self)
        dlg.grab_set()
        dlg.resizable(False, False)
        frame = ttk.Frame(dlg, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Отмеченные типы заменяются на теги:").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))

        variables: dict[str, tk.BooleanVar] = {}
        per_col = (len(SETTING_TYPES) + 1) // 2
        for i, (code, label) in enumerate(SETTING_TYPES):
            var = tk.BooleanVar(value=code in self.enabled_types)
            variables[code] = var
            col = i // per_col
            row = i % per_col + 1
            cb = ttk.Checkbutton(frame, text=label, variable=var)
            cb.grid(row=row, column=col, sticky="w", padx=(0, 24), pady=2)

        ttk.Label(frame, foreground="#666666",
                  text="Добавленное вручную обезличивается всегда.\n"
                       "Выбор запоминается для следующих запусков.").grid(
            row=per_col + 1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        btns = ttk.Frame(frame)
        btns.grid(row=per_col + 2, column=0, columnspan=2, sticky="e", pady=(12, 0))

        def set_all(value: bool):
            for var in variables.values():
                var.set(value)

        ttk.Button(btns, text="Все", width=7,
                   command=lambda: set_all(True)).pack(side="left")
        ttk.Button(btns, text="Ничего", width=8,
                   command=lambda: set_all(False)).pack(side="left", padx=(4, 12))
        ttk.Button(btns, text="ОК", width=9, command=lambda: (
            self._set_enabled_types({c for c, v in variables.items() if v.get()}),
            dlg.destroy())).pack(side="left")
        ttk.Button(btns, text="Отмена", width=9,
                   command=dlg.destroy).pack(side="left", padx=(4, 0))
        dlg.bind("<Return>", lambda e: (
            self._set_enabled_types({c for c, v in variables.items() if v.get()}),
            dlg.destroy()))
        dlg.bind("<Escape>", lambda e: dlg.destroy())

    def _set_enabled_types(self, types: set):
        types = set(types) | {"OTHER"}  # ручной тип «Другое» всегда включён
        self.enabled_types = types
        config.save_settings({"enabled_types": sorted(types)})
        for fs in self.files:
            for e in fs.entities:
                if e.source == "auto":
                    e.enabled = e.type in types
        if self.current:
            self._render_text()
            self._render_tree()
        off = [label for code, label in SETTING_TYPES if code not in types]
        if off:
            self.status.set("Не обезличиваются: " + ", ".join(off))
        else:
            self.status.set("Обезличиваются все типы данных")

    # ---------------- корректировка ----------------

    def toggle_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        tag = sel[0]
        state = None
        for fs in self.files:
            for e in fs.entities:
                if e.tag == tag:
                    if state is None:
                        state = not e.enabled
                    e.enabled = state
        self._render_text()
        self._render_tree()
        if self.tree.exists(tag):
            self.tree.selection_set(tag)

    def add_manual(self):
        if self.current is None or self.show_result.get():
            return
        try:
            fragment = self.text.get(tk.SEL_FIRST, tk.SEL_LAST)
        except tk.TclError:
            messagebox.showinfo(APP_TITLE, "Сначала выделите текст в документе")
            return
        fragment = self._clean_selection(fragment)
        if len(fragment) < 2:
            return
        etype = MANUAL_TYPES[self.manual_type.current()][0]
        added = 0
        for fs in self.files:
            if fs.loaded is None:
                continue
            for start, stop in engine.find_manual_occurrences(fs.loaded.text, fragment):
                cand = Entity(etype, start, stop, fragment,
                              norm_key=fragment.lower(), source="manual")
                clash = [x for x in fs.entities if x.overlaps(cand)]
                if any(x.enabled for x in clash):
                    continue
                # исключённая сущность под новой ручной больше не нужна
                for x in clash:
                    fs.entities.remove(x)
                self.registry.assign(cand)
                fs.entities.append(cand)
                added += 1
            fs.entities.sort(key=lambda x: x.start)
        if added:
            self.status.set(f"Добавлено вхождений: {added} (тип {ENTITY_TYPES[etype]})")
            self._render_text()
            self._render_tree()
        else:
            messagebox.showinfo(
                APP_TITLE,
                "Не добавлено: фрагмент уже входит в найденную сущность.")

    def _clean_selection(self, fragment: str) -> str:
        """Выделение мышью: дотягиваем до границ слова и отрезаем знаки по краям."""
        try:
            start = self.text.count("1.0", tk.SEL_FIRST, "chars")[0]
            stop = self.text.count("1.0", tk.SEL_LAST, "chars")[0]
            full = self.current.loaded.text
        except Exception:
            return fragment.strip(" \t\n.,;:!?")

        def is_word(ch: str) -> bool:
            return ch.isalnum() or ch in "-_"

        while start > 0 and is_word(full[start - 1]) and is_word(full[start]):
            start -= 1
        while stop < len(full) and stop > 0 and is_word(full[stop]) and is_word(full[stop - 1]):
            stop += 1
        return full[start:stop].strip(" \t\r\n.,;:!?()[]")

    # ---------------- сохранение ----------------

    def save_results(self):
        ok_files = [fs for fs in self.files if fs.loaded is not None]
        if not ok_files:
            return
        used_tags = {e.tag for fs in ok_files for e in fs.entities
                     if e.enabled and e.tag}
        if self.batch_folder:
            out_dir = filedialog.askdirectory(
                title="Куда сохранить обезличенные файлы",
                initialdir=self.batch_folder)
            if not out_dir:
                return
            saved, leaks = [], []
            for fs in ok_files:
                out = writers.anon_output_path(fs.path, out_dir)
                leaks += writers.save_anonymized(fs.loaded, fs.entities, out)
                saved.append(out)
            map_path = os.path.join(out_dir, "_mapping.json")
            self._save_mapping(map_path, [fs.path for fs in ok_files], used_tags)
            self._done_message(saved, map_path, leaks)
        else:
            fs = ok_files[0]
            default = writers.anon_output_path(fs.path)
            out = filedialog.asksaveasfilename(
                title="Сохранить обезличенный файл",
                initialdir=os.path.dirname(default),
                initialfile=os.path.basename(default),
                defaultextension=os.path.splitext(default)[1])
            if not out:
                return
            leaks = writers.save_anonymized(fs.loaded, fs.entities, out)
            base = os.path.splitext(out)[0]
            if base.lower().endswith(".anon"):
                base = base[:-5]
            map_path = base + ".mapping.json"
            self._save_mapping(map_path, [fs.path], used_tags)
            self._done_message([out], map_path, leaks)

    def _save_mapping(self, path: str, files: list[str], used_tags: set):
        mapping = self.registry.to_mapping(files)
        mapping["tags"] = {t: r for t, r in mapping["tags"].items() if t in used_tags}
        import json
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        # вкладка «Восстановление» работает с только что сохранённой таблицей
        self._mapping_path = path
        self._mapping = None

    def _done_message(self, saved: list[str], map_path: str, leaks: list[str] = ()):
        if leaks:
            messagebox.showwarning(APP_TITLE, (
                "Внимание: в сохранённом файле остались открытыми значения:\n\n"
                + "\n".join(leaks[:20])
                + "\n\nНе отправляйте файл в ИИ — проверьте и сохраните заново."))
        messagebox.showinfo(APP_TITLE, (
            f"Сохранено файлов: {len(saved)}\n\n"
            f"Таблица соответствий:\n{map_path}\n\n"
            "ВАЖНО: файл соответствий содержит исходные персональные данные. "
            "Не отправляйте его в облачные сервисы — он нужен только для "
            "локального восстановления."))
        self.status.set(f"Сохранено: {len(saved)} файл(ов) + таблица соответствий")

    # ---------------- вкладка «Восстановление» ----------------

    def _build_restore_tab(self):
        top = ttk.Frame(self.tab_restore, padding=(8, 6))
        top.pack(fill="x")
        ttk.Button(top, text="Файл ответа LLM…",
                   command=self._pick_answer).pack(side="left")
        ttk.Button(top, text="Файл соответствий…",
                   command=self._pick_mapping).pack(side="left", padx=6)
        self.btn_restore_save = ttk.Button(
            top, text="Сохранить восстановленный…",
            command=self._save_restored, state="disabled")
        self.btn_restore_save.pack(side="left", padx=(10, 0))

        self.restore_info = tk.StringVar(
            value="Выберите файл с ответом LLM (txt/md/docx) и файл соответствий (*.mapping.json / _mapping.json)")
        ttk.Label(self.tab_restore, textvariable=self.restore_info,
                  padding=(10, 2)).pack(anchor="w")

        frame = ttk.Frame(self.tab_restore)
        frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self.restore_text = tk.Text(frame, wrap="word", font=("Segoe UI", 10),
                                    state="disabled")
        rys = ttk.Scrollbar(frame, command=self.restore_text.yview)
        self.restore_text.configure(yscrollcommand=rys.set)
        self.restore_text.pack(side="left", fill="both", expand=True)
        rys.pack(side="right", fill="y")

        self._answer_path: str | None = None
        self._mapping: dict | None = None
        self._mapping_path: str | None = None
        self._restored: str | None = None

    def _pick_answer(self):
        path = filedialog.askopenfilename(
            title="Файл с ответом LLM",
            filetypes=[("Текст и документы", "*.txt *.md *.docx"), ("Все файлы", "*.*")])
        if path:
            self._answer_path = path
            self._try_restore()

    def _pick_mapping(self):
        path = filedialog.askopenfilename(
            title="Файл соответствий",
            filetypes=[("Таблица соответствий", "*.json"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            self._mapping = load_mapping(path)
            self._mapping_path = path
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Не удалось прочитать файл соответствий:\n{e}")
            return
        self._try_restore()

    def _try_restore(self):
        # таблицу перечитываем с диска: её могли пересохранить на первой вкладке
        path = getattr(self, "_mapping_path", None)
        if path and os.path.exists(path):
            try:
                self._mapping = load_mapping(path)
            except Exception:
                pass
        parts = []
        if self._answer_path:
            parts.append(os.path.basename(self._answer_path))
        if self._mapping:
            parts.append(f"тегов в таблице: {len(self._mapping['tags'])}")
        self.restore_info.set(" | ".join(parts) if parts else "")
        if not (self._answer_path and self._mapping):
            return
        try:
            loaded = readers.load(self._answer_path)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Не удалось прочитать файл ответа:\n{e}")
            return
        restored, leftover = engine.deanonymize_text(loaded.text, self._mapping)
        self._restored = restored
        self.restore_text.configure(state="normal")
        self.restore_text.delete("1.0", "end")
        self.restore_text.insert("1.0", restored)
        self.restore_text.configure(state="disabled")
        self.btn_restore_save.configure(state="normal")
        if leftover:
            self.restore_info.set(
                "Внимание, не найдены в таблице: " + ", ".join(leftover))
        else:
            self.restore_info.set("Все теги восстановлены. Проверьте текст и сохраните.")

    def _save_restored(self):
        if self._restored is None or not self._answer_path:
            return
        default = writers.restored_output_path(self._answer_path)
        out = filedialog.asksaveasfilename(
            title="Сохранить восстановленный файл",
            initialdir=os.path.dirname(default),
            initialfile=os.path.basename(default),
            defaultextension=os.path.splitext(default)[1])
        if not out:
            return
        writers.save_text(self._restored, out)
        messagebox.showinfo(APP_TITLE, f"Сохранено:\n{out}")


def run():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    run()
