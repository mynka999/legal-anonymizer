# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: onedir, без консоли, модели Natasha и словари pymorphy2 внутри."""
import os
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

datas = []
# данные пакетов: модели NER/эмбеддинги (natasha), шаблон docx и пр.
for pkg in ("natasha", "navec", "slovnet", "razdel", "yargy", "docx",
            "pymorphy2_dicts_ru"):
    datas += collect_data_files(pkg)
# метаданные дистрибутивов: pymorphy2 ищет словари через pkg_resources entry points
for dist in ("pymorphy2", "pymorphy2-dicts-ru"):
    datas += copy_metadata(dist)

# встроенный движок Tesseract OCR (vendor/tesseract) -> папка tesseract/ в сборке
_vendor = os.path.join(os.getcwd(), "vendor", "tesseract")
if os.path.isdir(_vendor):
    for root, _dirs, files in os.walk(_vendor):
        rel = os.path.relpath(root, _vendor)
        dest = "tesseract" if rel == "." else os.path.join("tesseract", rel)
        for name in files:
            datas.append((os.path.join(root, name), dest))
else:
    print("ВНИМАНИЕ: vendor/tesseract не найден — соберите его "
          "через tools/prepare_tesseract.py, иначе OCR не попадёт в exe")

a = Analysis(
    ["launcher.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=["pymorphy2_dicts_ru", "pkg_resources"],
    hookspath=[],
    runtime_hooks=[],
    excludes=["matplotlib", "numpy.f2py", "PIL.ImageQt"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="Анонимизатор",
    debug=False,
    console=False,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Анонимизатор",
)
