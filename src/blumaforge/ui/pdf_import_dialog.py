"""Review dialog for EXPERIMENTAL PDF channel extraction. Nothing is written until the person confirms."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import os

from ..services import ai_analyzer as ai, pdf_extract as px
from ..services.pdf_import import create_fixture_from_pdf, create_fixture_from_pdf_file
from .widgets import muted


class ExtractWorker(QThread):
    done = Signal(object)
    failed = Signal(str, str)
    progress = Signal(int, int)

    def __init__(self, path: str):
        super().__init__()
        self.path, self._cancel = path, False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            def cb(done, total):
                self.progress.emit(done, total)
                return not self._cancel
            self.done.emit(px.extract(self.path, cb))
        except px.ExtractionError as exc:
            self.failed.emit(exc.code, str(exc))
        except Exception as exc:  # a parser bug must never crash the app
            self.failed.emit("PDF-ERROR", str(exc))


class AiWorker(QThread):
    done = Signal(object)
    failed = Signal(str, str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except (ai.AiError, px.ExtractionError) as exc:
            self.failed.emit(getattr(exc, "code", "AI-ERROR"), str(exc))
        except Exception as exc:
            self.failed.emit("AI-ERROR", str(exc))


class PdfImportDialog(QDialog):
    COLS = 4

    def __init__(self, parent, ctx, manual: dict, manufacturer: str = "", model: str = ""):
        super().__init__(parent)
        self.ctx, self.tr, self.manual = ctx, ctx.tr, manual
        t = self.tr
        self.setWindowTitle(t("pdf.title"))
        self.resize(980, 640)
        self.candidates: list[px.Candidate] = []
        self.created_id: str | None = None
        self.worker: ExtractWorker | None = None
        self._loading = False
        self.ai_sync = False          # tests run the AI call inline
        self._ai_key: str | None = None
        self.ask_ai = self._ask_ai    # injectable: returns (api_key, model) after explicit consent, or None
        self.make_analyzer = self._make_analyzer
        self.detect_local = ai.detect_local
        self.ai_findings: list[ai.Finding] = []
        self._ai_worker = None

        root = QVBoxLayout(self)
        exp = QLabel("⚠ EXPERIMENTAL — " + t("pdf.experimental")); exp.setObjectName("planned"); exp.setWordWrap(True)
        root.addWidget(exp)
        root.addWidget(muted(f"{manual['file_name']}"))
        self.status = QLabel(t("pdf.analyzing")); root.addWidget(self.status)
        self.bar = QProgressBar(); self.bar.setRange(0, 0); root.addWidget(self.bar)

        form = QFormLayout()
        self.f_manufacturer = QLineEdit(manufacturer); self.f_model = QLineEdit(model)
        form.addRow(t("ov.manufacturer"), self.f_manufacturer); form.addRow(t("ov.model"), self.f_model)
        root.addLayout(form)

        split = QSplitter()
        root.addWidget(split, 1)
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel(t("pdf.modes")))
        self.list = QListWidget(); self.list.currentRowChanged.connect(self.show_candidate)
        ll.addWidget(self.list)
        split.addWidget(left)
        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, self.COLS)
        self.table.setHorizontalHeaderLabels([t("pdf.col_channels"), t("col.name"), t("pdf.col_attribute"), t("pdf.col_ranges")])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.itemChanged.connect(self._edited)
        rl.addWidget(self.table, 1)
        b_del = QPushButton(t("pdf.delete_row")); b_del.clicked.connect(self.delete_row); rl.addWidget(b_del)
        self.warn = QPlainTextEdit(); self.warn.setReadOnly(True); self.warn.setMaximumHeight(110); rl.addWidget(self.warn)
        split.addWidget(right); split.setStretchFactor(1, 3)

        row = QHBoxLayout()
        self.btn_ai = QPushButton(t("ai.extract")); self.btn_ai.clicked.connect(self.ai_extract)
        self.btn_ai_review = QPushButton(t("ai.review")); self.btn_ai_review.clicked.connect(self.ai_review)
        row.addWidget(self.btn_ai); row.addWidget(self.btn_ai_review); row.addStretch()
        self.btn_create = QPushButton(t("pdf.create")); self.btn_create.setEnabled(False); self.btn_create.clicked.connect(self.create)
        self.btn_cancel = QPushButton(t("btn.close")); self.btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.btn_create); row.addWidget(self.btn_cancel)
        root.addLayout(row)

    # ---------- extraction ----------
    def start(self):
        self.worker = ExtractWorker(self.manual["stored_path"])
        self.worker.done.connect(self.load_candidates)
        self.worker.failed.connect(self.on_failed)
        self.worker.progress.connect(lambda d, n: (self.bar.setRange(0, n), self.bar.setValue(d)))
        self.worker.start()

    def run_sync(self):
        """Blocking variant (tests, scripts)."""
        try:
            self.load_candidates(px.extract(self.manual["stored_path"]))
        except px.ExtractionError as exc:
            self.on_failed(exc.code, str(exc))

    def on_failed(self, code: str, message: str):
        self.bar.setVisible(False)
        key = f"pdf.err.{code}"
        self.status.setText(self.tr(key) if self.tr(key) != key else message)

    def load_candidates(self, cands: list[px.Candidate]):
        self.bar.setVisible(False)
        self.candidates = list(cands)
        self.list.clear()
        for c in self.candidates:
            it = QListWidgetItem(self.tr("pdf.mode_item", name=("🤖 " if c.ai else "") + c.name, n=len(c.channels), fp=c.footprint, conf=c.confidence))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if c.confidence != "LOW" and not c.ai else Qt.Unchecked)   # AI proposals are opt-in
            self.list.addItem(it)
        if not self.candidates:
            self.status.setText(self.tr("pdf.none_found")); self.btn_create.setEnabled(False); return
        self.status.setText(self.tr("pdf.found", n=len(self.candidates)))
        self.btn_create.setEnabled(True)
        self.list.setCurrentRow(0)

    # ---------- AI analyzers (opt-in, user's own API key) ----------
    @staticmethod
    def _make_analyzer(c: dict):
        if c["provider"] == "local":
            return ai.AiAnalyzer.local_model(c["model"], c["url"])
        return ai.AiAnalyzer(c["key"], c["model"])

    def _ask_ai(self, what: str) -> dict | None:
        t = self.tr
        d = QDialog(self); d.setWindowTitle(t("ai.title"))
        form = QFormLayout(d)
        prov = QComboBox(); prov.addItem(t("ai.provider_local"), "local"); prov.addItem(t("ai.provider_cloud"), "cloud")
        note = QLabel(); note.setWordWrap(True)
        url = QLineEdit(ai.LOCAL_DEFAULT_URL)
        lmodel = QComboBox(); lmodel.setEditable(True)
        found = self.detect_local()
        if found:
            url.setText(found[0]["url"]); lmodel.addItems(found[0]["models"])
        key = QLineEdit(self._ai_key or os.environ.get("ANTHROPIC_API_KEY", "")); key.setEchoMode(QLineEdit.Password)
        cmodel = QLineEdit(ai.DEFAULT_MODEL)
        rows = {"local": [(t("ai.url"), url), (t("ai.model"), lmodel)], "cloud": [(t("ai.key"), key), (t("ai.model"), cmodel)]}
        form.addRow(t("ai.provider"), prov); form.addRow(note)
        w = {k: [] for k in rows}
        for k, items in rows.items():
            for label, widget in items:
                lab = QLabel(label); form.addRow(lab, widget); w[k] += [lab, widget]

        def sync():
            k = prov.currentData()
            note.setText(t("ai.note_local", file=self.manual["file_name"]) if k == "local" else t("ai.consent", what=what, file=self.manual["file_name"]))
            for kk, ws in w.items():
                for x in ws:
                    x.setVisible(kk == k)
        prov.currentIndexChanged.connect(lambda _i: sync()); sync()
        if not found:
            note.setText(note.text() + "\n" + t("ai.local_none"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        form.addRow(bb)
        if not d.exec():
            return None
        if prov.currentData() == "local":
            return {"provider": "local", "url": url.text().strip(), "model": lmodel.currentText().strip(), "key": ""}
        if not key.text().strip():
            return None
        self._ai_key = key.text().strip()      # memory only, never stored
        return {"provider": "cloud", "key": self._ai_key, "model": cmodel.text().strip(), "url": ""}

    def _run_ai(self, what: str, fn, on_done):
        creds = self.ask_ai(what)
        if not creds:
            return
        try:
            analyzer = self.make_analyzer(creds)
        except ai.AiError as exc:
            self.status.setText("✖ " + self._ai_msg(exc.code)); return
        self.status.setText(self.tr("ai.working")); self.btn_ai.setEnabled(False); self.btn_ai_review.setEnabled(False)

        def finish(result):
            self.btn_ai.setEnabled(True); self.btn_ai_review.setEnabled(True); on_done(result)

        def fail(code, _msg):
            self.btn_ai.setEnabled(True); self.btn_ai_review.setEnabled(True)
            if code == "AI-AUTH":
                self._ai_key = None
            self.status.setText("✖ " + self._ai_msg(code))
        if self.ai_sync:
            try:
                finish(fn(analyzer))
            except (ai.AiError, px.ExtractionError) as exc:
                fail(getattr(exc, "code", "AI-ERROR"), str(exc))
            return
        self._ai_worker = AiWorker(lambda: fn(analyzer))
        self._ai_worker.done.connect(finish); self._ai_worker.failed.connect(fail); self._ai_worker.start()

    def _ai_msg(self, code: str) -> str:
        key = "ai.err." + code
        m = self.tr(key)
        return m if m != key else self.tr("ai.err.AI-ERROR") + f" ({code})"

    def ai_extract(self):
        self._run_ai(self.tr("ai.what_extract"), lambda a: a.extract(px.document_text(self.manual["stored_path"])), self._ai_extracted)

    def _ai_extracted(self, cands):
        if not cands:
            self.status.setText(self.tr("ai.none")); return
        keep = [c for c in self.candidates if not c.ai]
        self.load_candidates(keep + list(cands))
        self.status.setText(self.tr("ai.found", n=len(cands)))
        self.list.setCurrentRow(len(keep))

    def ai_review(self):
        row = self.list.currentRow()
        if not (0 <= row < len(self.candidates)):
            self.status.setText(self.tr("ai.pick_mode")); return
        cand = self.candidates[row]
        self._run_ai(self.tr("ai.what_review"), lambda a: a.review(cand, px.document_text(self.manual["stored_path"])),
                     lambda f: self._ai_reviewed(row, f))

    def _ai_reviewed(self, row: int, findings):
        self.ai_findings = findings
        c = self.candidates[row]
        lines = [f"AI-REVIEW [{f.severity}]" + (f" ch{f.channel}" if f.channel else "") + f": {f.message}" for f in findings]
        c.warnings = [w for w in c.warnings if not w.startswith("AI-REVIEW")] + lines
        self.status.setText(self.tr("ai.reviewed", n=len(findings)))
        self.show_candidate(row)

    # ---------- review table ----------
    def show_candidate(self, row: int):
        if not (0 <= row < len(self.candidates)):
            return
        c = self.candidates[row]
        self._loading = True
        self.table.setRowCount(0)
        for ch in c.channels:
            i = self.table.rowCount(); self.table.insertRow(i)
            for col, val in enumerate((ch.spec, ch.name, ch.attribute, px.format_ranges(ch.ranges))):
                self.table.setItem(i, col, QTableWidgetItem(val))
        self.table.resizeColumnsToContents()
        self._loading = False
        self.warn.setPlainText("\n".join(c.warnings + [n for ch in c.channels for n in ch.notes]))

    def _edited(self, item: QTableWidgetItem):
        if self._loading:
            return
        c = self.candidates[self.list.currentRow()]
        ch = c.channels[item.row()]
        text = item.text().strip()
        try:
            if item.column() == 0:
                offs = px.parse_channel_spec(text)
                if not offs:
                    raise ValueError(text)
                ch.offsets = offs
            elif item.column() == 1:
                ch.name = text
            elif item.column() == 2:
                ch.attribute = text
            else:
                ch.ranges = px.parse_ranges_text(text)
        except ValueError:
            QMessageBox.warning(self, self.tr("msg.error"), self.tr("pdf.bad_cell", value=text))
            self.show_candidate(self.list.currentRow())

    def delete_row(self):
        r, ci = self.table.currentRow(), self.list.currentRow()
        if r >= 0 and ci >= 0:
            del self.candidates[ci].channels[r]
            self.show_candidate(ci)

    # ---------- create ----------
    def confirm(self) -> bool:
        return QMessageBox.question(self, self.tr("pdf.create"), self.tr("pdf.confirm")) == QMessageBox.Yes

    def create(self):
        chosen = [(c.name, c.channels) for i, c in enumerate(self.candidates) if self.list.item(i).checkState() == Qt.Checked and c.channels]
        if not chosen:
            QMessageBox.information(self, self.tr("pdf.title"), self.tr("pdf.pick_mode")); return
        if not self.f_manufacturer.text().strip() or not self.f_model.text().strip():
            QMessageBox.information(self, self.tr("pdf.title"), self.tr("pdf.need_names")); return
        if not self.confirm():
            return
        try:
            if self.manual.get("id") is None:   # PDF not attached to any fixture: create from scratch
                self.created_id = create_fixture_from_pdf_file(self.ctx.registry, self.manual["stored_path"], self.f_manufacturer.text(), self.f_model.text(), chosen)
            else:
                self.created_id = create_fixture_from_pdf(self.ctx.registry, self.manual["id"], self.f_manufacturer.text(), self.f_model.text(), chosen)
        except (ValueError, KeyError) as exc:
            QMessageBox.warning(self, self.tr("msg.error"), str(exc)); return
        self.accept()

    def reject(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel(); self.worker.wait(3000)
        super().reject()
