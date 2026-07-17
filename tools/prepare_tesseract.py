# -*- coding: utf-8 -*-
"""Собирает минимальный runtime Tesseract в vendor/tesseract/ для встраивания в exe.

Копирует движок и языковые данные (rus+eng) из системной установки Tesseract.
Инструменты обучения (lstmtraining, text2image и т.п.) и лишние данные не берутся.
Запуск:  python tools/prepare_tesseract.py
"""
from __future__ import annotations

import os
import shutil
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(PROJECT, "vendor", "tesseract")

SYSTEM_DIRS = [
    r"C:\Program Files\Tesseract-OCR",
    r"C:\Program Files (x86)\Tesseract-OCR",
]
# tessdata может лежать отдельно (напр. в профиле пользователя)
EXTRA_TESSDATA = [
    r"C:\Program Files\Tesseract-OCR\tessdata",
    os.path.expanduser(r"~\tessdata"),
]

NEEDED_LANGS = ["rus.traineddata", "eng.traineddata"]
# osd.traineddata не нужен при --psm 4 (без определения ориентации) — экономим ~10 МБ


def find_install() -> str:
    for d in SYSTEM_DIRS:
        if os.path.exists(os.path.join(d, "tesseract.exe")):
            return d
    which = shutil.which("tesseract")
    if which:
        return os.path.dirname(which)
    sys.exit("Не найдена установка Tesseract. Установите её или укажите путь вручную.")


def find_lang(name: str) -> str | None:
    for d in EXTRA_TESSDATA:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def main():
    install = find_install()
    print(f"Источник Tesseract: {install}")

    if os.path.exists(VENDOR):
        shutil.rmtree(VENDOR)
    os.makedirs(os.path.join(VENDOR, "tessdata"), exist_ok=True)

    # exe + все DLL (это общий runtime движка)
    copied = 0
    shutil.copy2(os.path.join(install, "tesseract.exe"), VENDOR)
    for name in os.listdir(install):
        if name.lower().endswith(".dll"):
            shutil.copy2(os.path.join(install, name), VENDOR)
            copied += 1
    print(f"Скопировано DLL: {copied}")

    # служебные конфиги tesseract (крохотные, нужны движку)
    for sub in ("configs", "tessconfigs"):
        src = os.path.join(install, "tessdata", sub)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(VENDOR, "tessdata", sub))

    # языковые модели
    for lang in NEEDED_LANGS:
        src = find_lang(lang)
        if not src:
            sys.exit(f"Не найден языковой файл {lang}. "
                     f"Скачайте его в один из: {EXTRA_TESSDATA}")
        shutil.copy2(src, os.path.join(VENDOR, "tessdata", lang))
        print(f"Язык: {lang} <- {src}")

    size_mb = sum(
        os.path.getsize(os.path.join(root, f))
        for root, _, files in os.walk(VENDOR) for f in files
    ) / (1024 * 1024)
    print(f"\nГотово: {VENDOR}")
    print(f"Размер: {size_mb:.0f} МБ")


if __name__ == "__main__":
    main()
