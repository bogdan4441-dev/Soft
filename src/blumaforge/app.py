from __future__ import annotations

import os
import sys
from dataclasses import dataclass

from .i18n import Translator
from .paths import AppPaths, resolve_paths
from .services.discovery import Discovery
from .services.firmware import FirmwareRegistry
from .services.registry import FixtureRegistry
from .services.settings import Settings
from .storage.db import Database


@dataclass
class AppContext:
    paths: AppPaths
    settings: Settings
    tr: Translator
    db: Database
    registry: FixtureRegistry
    discovery: Discovery | None = None
    firmware: FirmwareRegistry | None = None


def create_context(env: dict | None = None) -> AppContext:
    paths = resolve_paths(env if env is not None else dict(os.environ)).ensure()
    settings = Settings(paths.settings_file)
    db = Database(paths.db_file)
    reg = FixtureRegistry(db, paths.backups, paths.documents / "Manuals")
    return AppContext(paths, settings, Translator(settings["language"]), db, reg, Discovery(reg, paths.library), FirmwareRegistry(db))


def run(argv: list[str]) -> int:
    from PySide6.QtWidgets import QApplication
    from .ui.main_window import MainWindow
    from .ui.themes import stylesheet

    app = QApplication(argv)
    ctx = create_context()
    app.setStyleSheet(stylesheet(ctx.settings["theme"], ctx.settings["density"], ctx.settings["contrast"]))
    win = MainWindow(ctx)
    win.show()
    code = app.exec()
    ctx.db.close()
    return code
