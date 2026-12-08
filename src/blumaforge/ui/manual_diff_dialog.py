"""Manual Version Diff + Fixture Impact Analysis dialog (EXPERIMENTAL). Read-only: nothing is written
to the fixture; the result is only recorded as an audit event."""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QPushButton, QVBoxLayout

from ..services import audit, manual_diff as md, pdf_extract as px
from .widgets import fill, make_table, muted


class DiffWorker(QThread):
    done = Signal(object)
    failed = Signal(str, str)

    def __init__(self, old: str, new: str, ir: dict):
        super().__init__()
        self.old, self.new, self.ir = old, new, ir

    def run(self):
        try:
            self.done.emit(md.diff_manuals(self.old, self.new, self.ir))
        except px.ExtractionError as exc:
            self.failed.emit(exc.code, str(exc))
        except Exception as exc:
            self.failed.emit("PDF-ERROR", str(exc))


class ManualDiffDialog(QDialog):
    def __init__(self, parent, ctx, fid: str, old: dict, new: dict):
        super().__init__(parent)
        self.ctx, self.tr, self.fid, self.old, self.new = ctx, ctx.tr, fid, old, new
        t = self.tr
        self.setWindowTitle(t("mdiff.title")); self.resize(960, 560)
        self.changes: list[md.Change] = []
        root = QVBoxLayout(self)
        banner = QLabel("⚠ EXPERIMENTAL — " + t("mdiff.experimental")); banner.setObjectName("planned"); banner.setWordWrap(True)
        root.addWidget(banner)
        root.addWidget(muted(f"{old['file_name']}  →  {new['file_name']}"))
        self.status = QLabel(t("pdf.analyzing")); root.addWidget(self.status)
        self.bar = QProgressBar(); self.bar.setRange(0, 0); root.addWidget(self.bar)
        self.table = make_table([t("mdiff.col.kind"), t("mdiff.col.mode"), t("mdiff.col.channel"), t("mdiff.col.old"), t("mdiff.col.new"), t("mdiff.col.impact")])
        root.addWidget(self.table)
        root.addWidget(muted(t("mdiff.safe_note")))
        close = QPushButton(t("btn.close")); close.clicked.connect(self.reject); root.addWidget(close)
        self.worker: DiffWorker | None = None

    def start(self):
        self.worker = DiffWorker(self.old["stored_path"], self.new["stored_path"], self.ctx.registry.document(self.fid))
        self.worker.done.connect(self.show_changes)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def run_sync(self):
        """Same work without a thread (tests, scripts)."""
        try:
            self.show_changes(md.diff_manuals(self.old["stored_path"], self.new["stored_path"], self.ctx.registry.document(self.fid)))
        except px.ExtractionError as exc:
            self._failed(exc.code, str(exc))

    def show_changes(self, changes: list[md.Change]):
        t = self.tr
        self.changes = changes
        self.bar.setVisible(False)
        self.status.setText(t("mdiff.none") if not changes else t("mdiff.count", n=len(changes)))
        fill(self.table, [[t("mdiff.kind." + c.kind), c.mode, c.channel, c.old, c.new, "; ".join(c.impact)] for c in changes])
        audit.record(self.ctx.db, "manual.diff", self.fid, old=self.old["file_name"], new=self.new["file_name"], summary=md.summary(changes))

    def _failed(self, code: str, msg: str):
        self.bar.setVisible(False)
        key = f"pdf.err.{code}"
        self.status.setText("✖ " + (self.tr(key) if self.tr(key) != key else msg))

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.worker.wait(2000)
        super().reject()
