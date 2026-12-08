"""Storage locations (Windows layout per product spec).

  %LOCALAPPDATA%/B-LumaForge/{database,cache,logs,temp,discovery}
  %APPDATA%/B-LumaForge/                 (settings, layout)
  <Documents>/B-LumaForge/{Fixtures,Manuals,Exports,Reports}

<Documents> is resolved through the Windows Known Folder API so OneDrive-redirected
folders work. ``BLUMAFORGE_HOME`` overrides everything (tests, portable runs)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

APP_DIR = "B-LumaForge"


@dataclass(frozen=True)
class AppPaths:
    local: Path
    roaming: Path
    documents: Path

    @property
    def database(self) -> Path:
        return self.local / "database"

    @property
    def db_file(self) -> Path:
        return self.database / "blumaforge.sqlite3"

    @property
    def logs(self) -> Path:
        return self.local / "logs"

    @property
    def backups(self) -> Path:
        return self.local / "backups"

    @property
    def library(self) -> Path:
        return self.documents / "Library"

    @property
    def settings_file(self) -> Path:
        return self.roaming / "settings.json"

    def ensure(self) -> "AppPaths":
        for p in (self.database, self.backups, self.local / "cache", self.logs, self.local / "temp",
                  self.local / "discovery", self.roaming,
                  *(self.documents / n for n in ("Fixtures", "Manuals", "Exports", "Reports", "Library"))):
            p.mkdir(parents=True, exist_ok=True)
        return self


def windows_documents_dir() -> Path:
    """Real 'Documents' folder via SHGetKnownFolderPath (handles OneDrive/redirected folders)."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    folderid_documents = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
    buf = ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folderid_documents), 0, None, ctypes.byref(buf)) == 0 and buf.value:
            return Path(buf.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(buf)
    return Path.home() / "Documents"


def resolve_paths(env: dict | None = None) -> AppPaths:
    env = os.environ if env is None else env
    if env.get("BLUMAFORGE_HOME"):
        home = Path(env["BLUMAFORGE_HOME"])
        return AppPaths(home / "local", home / "roaming", home / "documents")
    if os.name == "nt":
        local = Path(env.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_DIR
        roaming = Path(env.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_DIR
        try:
            docs = windows_documents_dir() / APP_DIR
        except Exception:  # pragma: no cover - fall back rather than fail to start
            docs = Path.home() / "Documents" / APP_DIR
    else:  # development on Linux/macOS
        local = Path(env.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_DIR
        roaming = Path(env.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP_DIR
        docs = Path.home() / "Documents" / APP_DIR
    return AppPaths(local, roaming, docs)


def resource_root() -> Path:
    """Directory holding resources/, registries/, schemas/ (source tree or PyInstaller bundle)."""
    import sys
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]
