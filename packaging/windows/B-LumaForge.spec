# PyInstaller spec (onedir). Build from repo root:  pyinstaller packaging/windows/B-LumaForge.spec --noconfirm
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).parents[1]  # SPECPATH = packaging/windows

a = Analysis(
    [str(ROOT / "packaging" / "windows" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    datas=[(str(ROOT / d), d) for d in ("resources", "config", "registries", "schemas")]
          + [(str(ROOT / "THIRD_PARTY_NOTICES.md"), "."), (str(ROOT / "LICENSE"), ".")]
          + collect_data_files("pdfminer") + collect_data_files("pypdfium2_raw") + collect_data_files("pypdfium2"),
    binaries=collect_dynamic_libs("pypdfium2_raw") + collect_dynamic_libs("pypdfium2"),
    hiddenimports=["blumaforge.selftest"] + collect_submodules("pdfplumber") + collect_submodules("pdfminer"),
    excludes=["tkinter", "pkg_resources", "setuptools", "PySide6.QtWebEngineCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.Qt3DCore"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="B-LumaForge", console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="B-LumaForge", upx=False)
