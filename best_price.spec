# -*- mode: python ; coding: utf-8 -*-
"""
Spec PyInstaller — BestPrice
Build : pyinstaller best_price.spec --noconfirm  (depuis le dossier best_price/)
Résultat : dist/BestPrice/BestPrice.exe  (mode dossier, démarrage rapide)
"""

from PyInstaller.utils.hooks import collect_data_files

hidden = [
    "matplotlib.backends.backend_qtagg",
    "matplotlib.backends.backend_agg",
    "pyodbc",
    "openpyxl",
]

mpl_datas = collect_data_files("matplotlib")

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=mpl_datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BestPrice",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="BestPrice",
)
