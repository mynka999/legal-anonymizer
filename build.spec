# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: onedir, без консоли, модели Natasha и словари pymorphy2 внутри."""
from PyInstaller.utils.hooks import collect_data_files, copy_metadata

datas = []
# данные пакетов: модели NER/эмбеддинги (natasha), шаблон docx и пр.
for pkg in ("natasha", "navec", "slovnet", "razdel", "yargy", "docx",
            "pymorphy2_dicts_ru"):
    datas += collect_data_files(pkg)
# метаданные дистрибутивов: pymorphy2 ищет словари через pkg_resources entry points
for dist in ("pymorphy2", "pymorphy2-dicts-ru"):
    datas += copy_metadata(dist)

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
