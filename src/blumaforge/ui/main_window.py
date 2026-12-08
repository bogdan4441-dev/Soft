from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget, QTextBrowser,
                               QVBoxLayout, QWidget)

from .. import DISPLAY_VERSION, FIXTUREIR_VERSION, __author__, __copyright__
from ..adapters import registry as adapter_registry
from ..core import diff
from ..core import fixtureir as fir
from ..paths import resource_root
from ..services import conversion, discovery, gdtf_share
from .fixture_detail import FixtureDetail
from .firmware_dialog import FirmwareDialog
from .manual_diff_dialog import ManualDiffDialog
from .pdf_import_dialog import PdfImportDialog
from .themes import stylesheet
from .widgets import card, fill, h1, make_table, muted, planned_page, status_text

ABOUT = ("B·LumaForge\n\nАвтор / Author:\nLightBohdan Ukraine\n\n© 2026 LightBohdan Ukraine\n\n"
         "FixtureIR: " + FIXTUREIR_VERSION)

PAGES = ["home", "registry", "inspect", "converter", "compare", "validation", "libraries", "manuals", "discovery",
         "settings", "about", "license", "components", "help"]


class CommandPalette(QDialog):
    """Ctrl+K: substring filter over registered commands; Enter runs the selected one."""

    def __init__(self, parent, tr, commands: list[tuple[str, callable]]):
        super().__init__(parent)
        self.setWindowTitle(tr("palette.title"))
        self.setModal(True)
        self.resize(520, 360)
        self.tr_, self.commands = tr, commands
        lay = QVBoxLayout(self)
        self.edit = QLineEdit(); self.edit.setPlaceholderText(tr("palette.placeholder"))
        self.list = QListWidget()
        lay.addWidget(self.edit); lay.addWidget(self.list)
        self.edit.textChanged.connect(self.refresh)
        self.edit.returnPressed.connect(self.run_selected)
        self.list.itemActivated.connect(lambda _i: self.run_selected())
        self.refresh("")

    def refresh(self, text: str):
        q = text.strip().lower()
        self.list.clear()
        hits = [(t, f) for t, f in self.commands if q in t.lower()]
        for t, f in hits:
            it = QListWidgetItem(t); it.setData(Qt.UserRole, f); self.list.addItem(it)
        if not hits:
            it = QListWidgetItem(self.tr_("palette.none")); it.setFlags(Qt.NoItemFlags); self.list.addItem(it)
        else:
            self.list.setCurrentRow(0)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Down, Qt.Key_Up) and self.list.count():
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, self.list.currentRow() + (1 if e.key() == Qt.Key_Down else -1))))
            return
        super().keyPressEvent(e)

    def run_selected(self):
        it = self.list.currentItem()
        fn = it.data(Qt.UserRole) if it else None
        if fn:
            self.accept()
            fn()


class ShareWorker(QThread):
    """Network step of an online search (no database access here)."""
    done = Signal(object)
    failed = Signal(str, str)

    def __init__(self, client, target_ir, mode, threshold):
        super().__init__()
        self.client, self.target_ir, self.mode, self.threshold = client, target_ir, mode, threshold

    def run(self):
        try:
            self.done.emit(discovery.prefetch_share(self.client, self.target_ir, self.mode, self.threshold))
        except gdtf_share.ShareError as exc:
            self.failed.emit(exc.code, exc.msg)
        except Exception as exc:
            self.failed.emit("SHARE-API", str(exc))


class CredentialsDialog(QDialog):
    def __init__(self, parent, tr, user: str):
        super().__init__(parent)
        self.setWindowTitle(tr("disc.share.login_title"))
        from PySide6.QtWidgets import QDialogButtonBox, QFormLayout
        form = QFormLayout(self)
        form.addRow(QLabel(tr("disc.share.login_note")))
        self.user, self.password = QLineEdit(user), QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        form.addRow(tr("disc.share.user"), self.user); form.addRow(tr("disc.share.password"), self.password)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); form.addRow(bb)

    def values(self) -> tuple[str, str]:
        return self.user.text().strip(), self.password.text()


class MainWindow(QMainWindow):
    def closeEvent(self, event):
        self.inspector.flush()  # unsaved edits survive as a recoverable draft
        super().closeEvent(event)

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.tr = ctx, ctx.tr
        tr = self.tr
        self.setWindowTitle(f"{tr('app.title')} {DISPLAY_VERSION}")
        self.resize(1280, 800)
        central = QWidget(); self.setCentralWidget(central)
        lay = QHBoxLayout(central); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.nav = QListWidget(); self.nav.setObjectName("nav"); self.nav.setFixedWidth(230)
        self.stack = QStackedWidget()
        lay.addWidget(self.nav); lay.addWidget(self.stack, 1)

        self.page_widgets: dict[str, QWidget] = {}
        self._build_home(); self._build_registry(); self._build_inspect(); self._build_converter(); self._build_compare()
        self._build_validation(); self._build_libraries(); self._build_manuals(); self._build_settings()
        self._build_discovery()
        self.page_widgets["about"] = self._text_page(tr("nav.about"), ABOUT + f"\n\n{tr('about.version')}: {DISPLAY_VERSION}\n{tr('about.platform')}\n\n{tr('about.alpha')}")
        self.page_widgets["license"] = self._text_page(tr("nav.license"), tr.license_text())
        self.page_widgets["components"] = self._text_page(tr("nav.components"), tr("components.text") + "\n\n" + self._notices())
        self.page_widgets["help"] = self._text_page(tr("nav.help"), tr("help.text"))
        for key in PAGES:
            item = QListWidgetItem(tr("nav." + key)); item.setData(Qt.UserRole, key); self.nav.addItem(item)
            self.stack.addWidget(self.page_widgets[key])
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.currentRowChanged.connect(lambda _r: self.refresh())
        self.nav.setCurrentRow(0)
        sc = QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_palette)
        sc.setContext(Qt.ApplicationShortcut)
        self.refresh()

    # ---------- helpers ----------
    def goto(self, key: str):
        self.nav.setCurrentRow(PAGES.index(key))

    def _notices(self) -> str:
        p = resource_root() / "THIRD_PARTY_NOTICES.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def _text_page(self, title: str, text: str) -> QWidget:
        w = QWidget(); l = QVBoxLayout(w); l.addWidget(h1(title))
        b = QTextBrowser(); b.setPlainText(text); l.addWidget(b)
        return w

    def _page(self, key: str, title: str) -> QVBoxLayout:
        w = QWidget(); l = QVBoxLayout(w); l.addWidget(h1(title)); self.page_widgets[key] = w
        return l

    def apply_look(self):
        s = self.ctx.settings
        QApplication.instance().setStyleSheet(stylesheet(s["theme"], s["density"], s["contrast"]))
        self.inspector.apply_mode()
        self.refresh()

    # ---------- pages ----------
    def _build_home(self):
        l = self._page("home", self.tr("app.title"))
        self.home_recent = make_table([self.tr("col.manufacturer"), self.tr("col.name"), self.tr("col.validation"), self.tr("col.state")])
        self.home_attention = make_table([self.tr("col.manufacturer"), self.tr("col.name"), self.tr("col.validation")])
        self.home_empty = muted(self.tr("home.empty"))
        l.addWidget(self.home_empty)
        l.addWidget(QLabel(self.tr("home.recent"))); l.addWidget(self.home_recent)
        l.addWidget(QLabel(self.tr("home.attention"))); l.addWidget(self.home_attention)

    def _registry_headers(self):
        t = self.tr
        base = [t("col.manufacturer"), t("col.name"), t("col.modes"), t("col.footprints"), t("col.validation"), t("col.state")]
        if self.ctx.settings["mode"] == "engineering":
            base += [t("col.firmware"), t("col.fixtureir"), t("col.source"), t("col.modified")]
        return base

    def _build_registry(self):
        l = self._page("registry", self.tr("nav.registry"))
        bar = QHBoxLayout()
        self.search = QLineEdit(); self.search.setPlaceholderText(self.tr("registry.search")); self.search.textChanged.connect(self.refresh_registry)
        b_imp = QPushButton(self.tr("btn.import_gdtf")); b_imp.clicked.connect(self.import_gdtf)
        b_pdf = QPushButton(self.tr("pdf.new")); b_pdf.clicked.connect(lambda: self.new_from_pdf())
        b_val = QPushButton(self.tr("btn.validate")); b_val.clicked.connect(self.validate_selected)
        b_del = QPushButton(self.tr("btn.delete")); b_del.clicked.connect(self.delete_selected)
        for w in (self.search, b_imp, b_pdf, b_val, b_del):
            bar.addWidget(w)
        l.addLayout(bar)
        self.reg_table = make_table(self._registry_headers())
        self.reg_table.cellDoubleClicked.connect(lambda r, _c: self.open_inspector(self._row_ids[r]))
        l.addWidget(self.reg_table)
        self._row_ids: list[str] = []

    def _build_inspect(self):
        l = self._page("inspect", self.tr("nav.inspect"))
        self.inspector = FixtureDetail(self.ctx)
        self.inspector.exportRequested.connect(self.export_fixture)
        self.inspector.manualRequested.connect(lambda fid: self.add_manual(fid))
        self.inspector.firmwareRequested.connect(self.open_firmware)
        self.inspector.saved.connect(lambda _fid: self.refresh())
        l.addWidget(self.inspector)

    def open_firmware(self, fid: str, dialog_factory=None):
        dlg = (dialog_factory or FirmwareDialog)(self, self.ctx, fid, self.ctx.registry.document(fid))
        if dialog_factory is None:
            dlg.exec()
        return dlg

    def _fixture_combo(self) -> QComboBox:
        c = QComboBox(); c.setMinimumWidth(260); return c

    def _build_converter(self):
        l = self._page("converter", self.tr("nav.converter"))
        t = self.tr
        row = QHBoxLayout()
        self.conv_fixture = self._fixture_combo()
        self.conv_target = QComboBox()
        for fmt, info in adapter_registry.load().items():  # all formats listed; non-operational ones are refused honestly
            self.conv_target.addItem(f"{fmt} — {info.export_status}", fmt)
        self.conv_run = QPushButton(t("btn.convert")); self.conv_run.clicked.connect(self.run_conversion)
        for w in (QLabel(t("conv.source")), self.conv_fixture, QLabel(t("conv.target")), self.conv_target, self.conv_run):
            row.addWidget(w)
        l.addLayout(row)
        l.addWidget(muted(t("conv.lossy_note")))
        self.conv_out = QPlainTextEdit(); self.conv_out.setReadOnly(True)
        l.addWidget(self.conv_out)

    def _build_compare(self):
        l = self._page("compare", self.tr("cmp.title"))
        t = self.tr
        row = QHBoxLayout()
        self.cmp_left, self.cmp_right = self._fixture_combo(), self._fixture_combo()
        self.cmp_rev_left, self.cmp_rev_right = QComboBox(), QComboBox()
        self.cmp_mode_left, self.cmp_mode_right = QComboBox(), QComboBox()
        for fx, rv, md in ((self.cmp_left, self.cmp_rev_left, self.cmp_mode_left), (self.cmp_right, self.cmp_rev_right, self.cmp_mode_right)):
            fx.currentIndexChanged.connect(lambda _i, fx=fx, rv=rv, md=md: self._fill_cmp_sides(fx, rv, md))
        self.cmp_defaults = QCheckBox(t("cmp.gdtf_defaults")); self.cmp_defaults.setChecked(True)
        b = QPushButton(t("btn.compare")); b.clicked.connect(self.run_compare)
        for w in (QLabel(t("cmp.left")), self.cmp_left, self.cmp_rev_left, self.cmp_mode_left):
            row.addWidget(w)
        l.addLayout(row)
        row2 = QHBoxLayout()
        for w in (QLabel(t("cmp.right")), self.cmp_right, self.cmp_rev_right, self.cmp_mode_right):
            row2.addWidget(w)
        l.addLayout(row2)
        row3 = QHBoxLayout()
        self.cmp_state, self.cmp_level = QComboBox(), QComboBox()
        self.cmp_state.addItem(t("cmp.all_states"), None)
        for st in ("MISSING_LEFT", "MISSING_RIGHT", "RANGE_DIFFERENCE", "RESOLUTION_DIFFERENCE", "SEMANTIC_DIFFERENCE"):
            self.cmp_state.addItem(t("diff." + st), st)
        self.cmp_level.addItem(t("cmp.all_levels"), None)
        for lv in diff.LEVELS:
            self.cmp_level.addItem(t("level." + lv), lv)
        self.cmp_state.currentIndexChanged.connect(lambda _i: self._show_cmp())
        self.cmp_level.currentIndexChanged.connect(lambda _i: self._show_cmp())
        for w in (self.cmp_defaults, b, QLabel(t("cmp.filter")), self.cmp_state, self.cmp_level):
            row3.addWidget(w)
        row3.addStretch()
        l.addLayout(row3)
        self.cmp_summary = QLabel(""); self.cmp_summary.setWordWrap(True)
        l.addWidget(self.cmp_summary)
        self.cmp_table = make_table([t("col.path"), t("col.level"), t("col.state_diff"), t("col.left"), t("col.right")])
        l.addWidget(self.cmp_table)
        self._cmp_res: dict | None = None

    def _fill_cmp_sides(self, fx: QComboBox, rv: QComboBox, md: QComboBox):
        """Revisions and modes of the fixture chosen in ``fx`` (revision/mode comparison)."""
        t, fid = self.tr, fx.currentData()
        rv.blockSignals(True); md.blockSignals(True)
        rv.clear(); md.clear()
        md.addItem(t("cmp.all_modes"), None)
        if fid:
            for r in self.ctx.registry.revisions(fid):
                rv.addItem(t("cmp.revision", rev=r["revision"]), r["revision"])
            for name in fir.mode_names(self.ctx.registry.document(fid)):
                md.addItem(name, name)
        rv.blockSignals(False); md.blockSignals(False)

    def _build_discovery(self):
        l = self._page("discovery", self.tr("nav.discovery"))
        t = self.tr
        badge = QLabel("⚗ EXPERIMENTAL — " + t("disc.local_only")); badge.setObjectName("planned"); badge.setWordWrap(True)
        l.addWidget(badge)
        row = QHBoxLayout()
        self.disc_fixture = self._fixture_combo()
        self.disc_mode = QComboBox()
        for m, k in (("SMART", "disc.mode.smart"), ("IDENTITY", "disc.mode.identity"), ("CHANNELS", "disc.mode.channels")):
            self.disc_mode.addItem(t(k), m)
        self.disc_threshold = QDoubleSpinBox(); self.disc_threshold.setRange(0.0, 1.0); self.disc_threshold.setSingleStep(0.05); self.disc_threshold.setValue(0.5)
        self.disc_registry = QCheckBox(t("disc.src.registry")); self.disc_registry.setChecked(True)
        self.disc_library = QCheckBox(t("disc.src.library")); self.disc_library.setChecked(True)
        self.disc_share = QCheckBox(t("disc.src.gdtf_share")); self.disc_share.setToolTip(t("disc.share.tip"))
        b_search = QPushButton(t("disc.search")); b_search.clicked.connect(self.run_discovery)
        b_lib = QPushButton(t("disc.open_library")); b_lib.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.paths.library))))
        for w in (QLabel(t("disc.fixture")), self.disc_fixture, self.disc_mode, QLabel(t("disc.threshold")), self.disc_threshold,
                  self.disc_registry, self.disc_library, self.disc_share, b_lib, b_search):
            row.addWidget(w)
        l.addLayout(row)
        l.addWidget(muted(t("disc.share.note")))
        l.addWidget(muted(t("disc.online_missing", sources=", ".join(discovery.NOT_CONNECTED))))
        l.addWidget(muted(t("disc.scores_note")))
        self.disc_summary = QLabel(""); self.disc_summary.setWordWrap(True); l.addWidget(self.disc_summary)
        self.disc_table = make_table([t("disc.col.overall"), "Identity", "Mode", "DMX", t("disc.col.function"), t("disc.col.physical"), "RDM",
                                      t("col.source"), t("disc.col.trust"), t("disc.col.depth"), t("disc.col.candidate"), t("col.state")])
        l.addWidget(self.disc_table)
        act = QHBoxLayout()
        self.disc_btns = {}
        for key, fn in (("compare", self.disc_compare), ("evidence", lambda: self._disc_act("evidence")), ("import", lambda: self._disc_act("import")),
                        ("reject", lambda: self._disc_act("reject"))):
            b = QPushButton(t("disc.act." + key)); b.clicked.connect(fn); act.addWidget(b); self.disc_btns[key] = b
        act.addStretch()
        l.addLayout(act)
        self._disc_rows: list[dict] = []
        self.share_sync = False                       # tests: run the network step inline instead of in a thread
        self.share_client = None
        self.ask_credentials = self._ask_credentials  # injectable for tests
        self.make_share_client = lambda user, pw: gdtf_share.GdtfShareClient(user, pw, cache_dir=self.ctx.paths.local / "discovery")

    def _ask_credentials(self) -> tuple[str, str] | None:
        dlg = CredentialsDialog(self, self.tr, self.ctx.settings["gdtf_share_user"])
        return dlg.values() if dlg.exec() == QDialog.Accepted else None

    def run_discovery(self):
        t, fid = self.tr, self.disc_fixture.currentData()
        if not fid:
            self.disc_summary.setText(t("disc.need_fixture")); fill(self.disc_table, []); self._disc_rows = []; return
        mode, thr = self.disc_mode.currentData(), self.disc_threshold.value()
        if not self.disc_share.isChecked():
            self._finish_discovery(fid, mode, thr, None, ""); return
        if self.share_client is None:  # first online use: the person signs in with their own GDTF Share account
            cred = self.ask_credentials()
            if not cred or not all(cred):
                self.disc_share.setChecked(False); self._finish_discovery(fid, mode, thr, None, ""); return
            self.share_client = self.make_share_client(*cred)
            self.ctx.settings.set(gdtf_share_user=cred[0])   # only the user name is remembered; the password stays in memory
        self.disc_summary.setText(t("disc.share.working"))
        ir = self.ctx.registry.document(fid)
        worker = ShareWorker(self.share_client, ir, mode, thr)
        worker.done.connect(lambda pre: self._finish_discovery(fid, mode, thr, pre, ""))
        worker.failed.connect(lambda code, msg: self._share_failed(fid, mode, thr, code, msg))
        self._share_worker = worker
        if self.share_sync:
            worker.run()
        else:
            worker.start()

    def _share_failed(self, fid, mode, thr, code, msg):
        if code == "SHARE-AUTH":
            self.share_client = None   # ask again next time
        key = f"disc.share.err.{code}"
        text = self.tr(key) if self.tr(key) != key else f"{code}: {msg}"
        self._finish_discovery(fid, mode, thr, None, "✖ GDTF Share: " + text)

    def _finish_discovery(self, fid, mode, thr, share, error):
        t, d = self.tr, self.ctx.discovery
        d.share_client = self.share_client
        d.search(fid, mode, thr, self.disc_registry.isChecked(), self.disc_library.isChecked(), share=share)
        self._show_discovery(fid)
        extra = ""
        if d.skipped:
            extra += f"  {t('disc.skipped', n=len(d.skipped))}"
        if share is not None and d.share_errors:
            extra += f"  {t('disc.share.partial', n=len(d.share_errors))}"
        self.disc_summary.setText(t("disc.found", n=len(self._disc_rows)) + extra + (("\n" + error) if error else ""))

    def _show_discovery(self, fid: str):
        t = self.tr
        keep = self.disc_table.currentRow()
        self._disc_rows = self.ctx.discovery.candidates(fid)
        f = lambda v: "—" if v is None else f"{v:.2f}"
        fill(self.disc_table, [[f"{r['overall']:.2f}", *(f(r["scores"].get(k)) for k in ("identity", "mode", "dmx", "function", "physical", "rdm")),
                                t("disc.src." + r["source"]), r["trust"], self._depth(r), r["label"], t("disc.status." + r["status"])] for r in self._disc_rows])
        if 0 <= keep < len(self._disc_rows):
            self.disc_table.selectRow(keep)

    def _depth(self, r: dict) -> str:
        return self.tr("disc.depth.listing") if r["source"] == "gdtf_share" and not r["meta"].get("deep") else self.tr("disc.depth.full")

    def _disc_selected(self) -> dict | None:
        r = self.disc_table.currentRow()
        return self._disc_rows[r] if 0 <= r < len(self._disc_rows) else None

    def _disc_act(self, what: str):
        c = self._disc_selected()
        if not c:
            return
        d = self.ctx.discovery
        try:
            if what == "evidence":
                d.use_as_evidence(c["id"])
            elif what == "reject":
                d.reject(c["id"])
            elif what == "import" and c["source"] == "gdtf_share" and self.share_client is None and not c["meta"].get("file"):
                QMessageBox.information(self, self.tr("disc.act.import"), self.tr("disc.share.need_login")); return
            else:
                new = d.import_to_sandbox(c["id"])
                self.refresh(); self.statusBar().showMessage(self.tr("disc.imported", id=new), 5000)
        except (ValueError, OSError, gdtf_share.ShareError) as exc:
            QMessageBox.warning(self, self.tr("msg.error"), str(exc)); return
        self._show_discovery(c["fixture_id"])

    def disc_compare(self):
        c = self._disc_selected()
        if not c:
            return None
        t = self.tr
        res = diff.compare(self.ctx.registry.document(c["fixture_id"]), self.ctx.discovery.candidate_document(c["id"]), gdtf_defaults=True)
        dlg = QDialog(self); dlg.setWindowTitle(c["label"]); dlg.resize(900, 520)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(t("cmp.summary", compared=res["compared"], diffs=len(res["differences"]), fidelity=res["semanticFidelity"])))
        tbl = make_table([t("col.path"), t("col.level"), t("col.state_diff"), t("col.left"), t("col.right")])
        fill(tbl, [[x["path"], t("level." + x["level"]), t("diff." + x["state"]), x["left"], x["right"]] for x in res["differences"]])
        lay.addWidget(tbl)
        self.disc_dialog = dlg
        dlg.exec()
        return res

    def _build_validation(self):
        l = self._page("validation", self.tr("nav.validation"))
        self.val_table = make_table([self.tr("col.name"), self.tr("col.severity"), self.tr("col.code"), self.tr("col.message")])
        l.addWidget(self.val_table)

    def _build_libraries(self):
        l = self._page("libraries", self.tr("nav.libraries"))
        t = self.tr
        tbl = make_table([t("col.format"), t("col.import"), t("col.export"), t("col.priority"), t("col.notes")])
        fill(tbl, [[a.label, a.import_status, a.export_status, a.priority, a.notes] for a in adapter_registry.load().values()])
        l.addWidget(tbl)

    def _build_manuals(self):
        l = self._page("manuals", self.tr("nav.manuals"))
        t = self.tr
        row = QHBoxLayout()
        self.man_fixture = self._fixture_combo()
        self.man_fixture.currentIndexChanged.connect(lambda _i: self.refresh_manuals())
        b_add = QPushButton(t("manual.add")); b_add.clicked.connect(lambda: self.add_manual(self.man_fixture.currentData()))
        b_open = QPushButton(t("manual.open")); b_open.clicked.connect(self.open_manual)
        b_rm = QPushButton(t("manual.remove")); b_rm.clicked.connect(self.remove_manual)
        b_new = QPushButton(t("pdf.new")); b_new.clicked.connect(lambda: self.new_from_pdf())
        b_ext = QPushButton(t("pdf.extract")); b_ext.clicked.connect(self.extract_from_manual)
        b_diff = QPushButton(t("mdiff.button")); b_diff.clicked.connect(self.diff_manuals)
        for w in (QLabel(t("manual.fixture")), self.man_fixture, b_add, b_open, b_new, b_ext, b_diff, b_rm):
            row.addWidget(w)
        l.addLayout(row)
        l.addWidget(muted(t("manual.note")))
        self.man_empty = muted(t("manual.empty"))
        l.addWidget(self.man_empty)
        self.man_table = make_table([t("col.name"), t("manual.col_file"), t("manual.col_size"), t("manual.col_added"), "SHA-256"])
        self.man_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.man_table.cellDoubleClicked.connect(lambda _r, _c: self.open_manual())
        l.addWidget(self.man_table)
        self._man_rows: list[dict] = []

    def refresh_manuals(self):
        t = self.tr
        names = {r.id: f"{r.manufacturer} — {r.name}" for r in self.ctx.registry.rows()}
        self._man_rows = self.ctx.registry.manuals(self.man_fixture.currentData())
        self.man_empty.setVisible(not self._man_rows)
        fill(self.man_table, [[names.get(m["fid"], m["fid"]), m["file_name"], f"{m['size'] / 1048576:.2f} MB", m["added_at"][:19].replace("T", " "), m["sha256"][:16] + "…"]
                              for m in self._man_rows])

    def diff_manuals(self, dialog_factory=None):
        """Compare the two selected manuals of one fixture (older = earlier added). Read-only."""
        rows = sorted({i.row() for i in self.man_table.selectedIndexes()})
        if len(rows) != 2:
            QMessageBox.information(self, self.tr("mdiff.title"), self.tr("mdiff.need_two")); return None
        a, b = sorted((self._man_rows[r] for r in rows), key=lambda m: (m["added_at"], m["id"]))
        if a["fid"] != b["fid"]:
            QMessageBox.information(self, self.tr("mdiff.title"), self.tr("mdiff.same_fixture")); return None
        dlg = (dialog_factory or ManualDiffDialog)(self, self.ctx, a["fid"], a, b)
        dlg.start()
        dlg.exec()
        return dlg

    def _man_error(self, exc: Exception) -> str:
        code = str(exc).split(":")[0]
        key = f"manual.err.{code}"
        return self.tr(key) if self.tr(key) != key else str(exc)

    def add_manual(self, fid: str | None = None, path: str | None = None):
        fid = fid or (self.selected_id() if hasattr(self, "reg_table") else None)
        if not fid:
            QMessageBox.information(self, self.tr("nav.manuals"), self.tr("manual.need_fixture")); return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, self.tr("manual.add"), str(self.ctx.paths.documents), "PDF (*.pdf)")
        if not path:
            return
        try:
            self.ctx.registry.add_manual(fid, path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, self.tr("msg.error"), self._man_error(exc)); return
        self.refresh()
        self.man_fixture.setCurrentIndex(max(0, self.man_fixture.findData(fid)))
        self.refresh_manuals()
        self.statusBar().showMessage(self.tr("manual.added", name=Path(path).name), 5000)
        self.goto("manuals")

    def _selected_manual(self) -> dict | None:
        r = self.man_table.currentRow()
        return self._man_rows[r] if 0 <= r < len(self._man_rows) else None

    def open_manual(self):
        m = self._selected_manual()
        if m and Path(m["stored_path"]).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(m["stored_path"]))

    def new_from_pdf(self, path: str | None = None, dialog_factory=None):
        """Create a brand-new fixture from a PDF manual, with no existing fixture needed."""
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, self.tr("pdf.new"), str(self.ctx.paths.documents), self.tr("pdf.filter"))
        if not path:
            return None
        from pathlib import Path as _P
        from ..services import doc_formats
        k = doc_formats.kind(path)
        if k == "image":
            QMessageBox.information(self, self.tr("pdf.new"), self.tr("pdf.no_ocr")); return None
        if k == "unknown":
            QMessageBox.warning(self, self.tr("msg.error"), self.tr("pdf.bad_format")); return None
        if k == "pdf":
            with open(path, "rb") as f:
                if not f.read(1024).lstrip(b"\xef\xbb\xbf\r\n ").startswith(b"%PDF-"):
                    QMessageBox.warning(self, self.tr("msg.error"), self._man_error(ValueError("MANUAL-001: not a PDF file (missing %PDF- header)")))
                    return None
        manual = {"id": None, "file_name": _P(path).name, "stored_path": path, "sha256": "", "fid": None}
        mf = md = ""
        if path.lower().endswith(".d4"):
            from ..services import avolites_d4
            mf, md = avolites_d4.identity(path)
        dlg = (dialog_factory or PdfImportDialog)(self, self.ctx, manual, mf, md)
        dlg.start() if hasattr(dlg, "start") and dialog_factory is None else None
        dlg.exec()
        if dlg.created_id:
            self.refresh()
            self.statusBar().showMessage(self.tr("pdf.created"), 8000)
            self.open_inspector(dlg.created_id)
        return dlg.created_id

    def extract_from_manual(self, dialog_factory=None):
        m = self._selected_manual()
        if not m:
            QMessageBox.information(self, self.tr("nav.manuals"), self.tr("pdf.select_manual")); return None
        meta = self.ctx.registry.document(m["fid"])["metadata"]
        dlg = (dialog_factory or PdfImportDialog)(self, self.ctx, m, meta.get("manufacturer", ""), meta.get("model", ""))
        dlg.start() if hasattr(dlg, "start") and dialog_factory is None else None
        dlg.exec()
        if dlg.created_id:
            self.refresh()
            self.statusBar().showMessage(self.tr("pdf.created"), 8000)
            self.open_inspector(dlg.created_id)
        return dlg.created_id

    def remove_manual(self):
        m = self._selected_manual()
        if m and QMessageBox.question(self, self.tr("manual.remove"), self.tr("manual.confirm_remove", name=m["file_name"])) == QMessageBox.Yes:
            self.ctx.registry.remove_manual(m["id"]); self.refresh_manuals()

    def _build_settings(self):
        l = self._page("settings", self.tr("nav.settings"))
        t, s = self.tr, self.ctx.settings
        self._setting_boxes = {}
        for key, opts in (("language", ["uk", "en"]), ("theme", ["dark", "light", "system"]),
                          ("density", ["comfortable", "compact", "dense"]), ("mode", ["standard", "engineering"]),
                          ("contrast", ["standard", "high"])):
            row = QHBoxLayout(); row.addWidget(QLabel(t("set." + key)))
            cb = QComboBox()
            for o in opts:
                cb.addItem(t("opt." + (f"contrast_{o}" if key == "contrast" else o)), o)
            cb.setCurrentIndex(opts.index(s[key]))
            cb.currentIndexChanged.connect(lambda _i, k=key, c=cb: self.change_setting(k, c.currentData()))
            self._setting_boxes[key] = cb
            row.addWidget(cb, 1); l.addLayout(row)
        l.addWidget(muted(t("set.restart_note"))); l.addStretch()

    def change_setting(self, key: str, value: str):
        self.ctx.settings.set(**{key: value})
        if key != "language":
            self.apply_look()
        cb = self._setting_boxes[key]
        cb.blockSignals(True); cb.setCurrentIndex(cb.findData(self.ctx.settings[key])); cb.blockSignals(False)

    # ---------- refresh ----------
    def refresh(self):
        rows = self.ctx.registry.rows()
        t = self.tr
        self.home_empty.setVisible(not rows)
        fill(self.home_recent, [[r.manufacturer, r.name, status_text(t, r.validation), r.state] for r in rows[:8]])
        fill(self.home_attention, [[r.manufacturer, r.name, status_text(t, r.validation)] for r in rows if r.validation in ("ERROR", "WARNING")])
        self.refresh_registry()
        for c in (self.conv_fixture, self.cmp_left, self.cmp_right, self.man_fixture, self.disc_fixture):
            cur = c.currentData()
            c.clear()
            for r in rows:
                c.addItem(f"{r.manufacturer} — {r.name}", r.id)
            if cur and c.findData(cur) >= 0:
                c.setCurrentIndex(c.findData(cur))
        if self.cmp_right.count() > 1 and self.cmp_right.currentIndex() == self.cmp_left.currentIndex():
            self.cmp_right.setCurrentIndex(1)
        self._fill_cmp_sides(self.cmp_left, self.cmp_rev_left, self.cmp_mode_left)
        self._fill_cmp_sides(self.cmp_right, self.cmp_rev_right, self.cmp_mode_right)
        self.refresh_manuals()
        vrows = []
        for r in rows:
            rep = self.ctx.registry.latest_report(r.id)
            for i in (rep or {}).get("issues", []):
                vrows.append([r.name, f"{ {'ERROR':'✖','WARNING':'⚠','INFO':'ⓘ'}[i['severity']] } {t('sev.' + i['severity'])}", i["code"], t.issue(i)])
        fill(self.val_table, vrows)

    def refresh_registry(self, *_):
        q = self.search.text() if hasattr(self, "search") else ""
        rows = self.ctx.registry.rows(q)
        heads = self._registry_headers()
        if self.reg_table.columnCount() != len(heads):
            self.reg_table.setColumnCount(len(heads)); self.reg_table.setHorizontalHeaderLabels(heads)
        self._row_ids = [r.id for r in rows]
        eng = self.ctx.settings["mode"] == "engineering"
        out = []
        for r in rows:
            row = [r.manufacturer, r.name, r.mode_count, "/".join(map(str, r.footprints)), status_text(self.tr, r.validation), r.state]
            if eng:
                row += [r.firmware, r.fixtureir_version, r.source, r.modified]
            out.append(row)
        fill(self.reg_table, out)

    # ---------- actions ----------
    def selected_id(self) -> str | None:
        r = self.reg_table.currentRow()
        return self._row_ids[r] if 0 <= r < len(self._row_ids) else None

    def open_inspector(self, fid: str):
        self.inspector.show_fixture(fid); self.goto("inspect")

    def import_gdtf(self, path: str | None = None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, self.tr("btn.import_gdtf"), str(self.ctx.paths.documents), "GDTF (*.gdtf)")
        if not path:
            return
        try:
            fid = self.ctx.registry.import_gdtf(path)
        except Exception as exc:
            QMessageBox.warning(self, self.tr("msg.error"), self.tr("registry.import_failed", error=str(exc))); return
        self.refresh(); self.goto("registry")
        self.statusBar().showMessage(self.tr("registry.imported", name=Path(path).name), 5000)
        return fid

    def validate_selected(self):
        fid = self.selected_id()
        if fid:
            self.ctx.registry.validate(fid); self.refresh()

    def validate_all(self):
        for r in self.ctx.registry.rows():
            self.ctx.registry.validate(r.id)
        self.refresh()

    def delete_selected(self):
        fid = self.selected_id()
        if not fid:
            return
        name = next(r.name for r in self.ctx.registry.rows() if r.id == fid)
        if QMessageBox.question(self, self.tr("btn.delete"), self.tr("registry.confirm_delete", name=name)) == QMessageBox.Yes:
            if self.inspector.fid == fid:
                self.inspector.dirty = False  # the fixture is going away: no draft to keep
                self.inspector.show_fixture(None)
            self.ctx.registry.delete(fid); self.refresh()

    def export_fixture(self, fid: str):
        if self.inspector.fid == fid and self.inspector.dirty:  # export always uses a saved revision
            if not self.inspector.confirm(self.tr("btn.export"), self.tr("edit.export_unsaved")):
                return
            if self.inspector.save() is None:
                return
        path, _ = QFileDialog.getSaveFileName(self, self.tr("btn.export"), str(self.ctx.paths.documents / "Exports"), "GDTF (*.gdtf)")
        if path:
            self._convert(fid, "GDTF", Path(path))

    def run_conversion(self):
        fid, fmt = self.conv_fixture.currentData(), self.conv_target.currentData()
        if not fid:
            return
        ext = {"GDTF": ".gdtf", "FIXTUREIR": ".fixtureir.json"}.get(fmt, ".out")
        out = self.ctx.paths.documents / "Exports" / f"{fid}{ext}"
        self._convert(fid, fmt, out)

    def _convert(self, fid: str, fmt: str, out: Path):
        t = self.tr
        try:
            s = conversion.convert_document(self.ctx.registry.document(fid), "FIXTUREIR", fmt, out, source_name=fid)
        except conversion.UnsupportedFormat as exc:
            info = adapter_registry.load().get(fmt)
            self.conv_out.setPlainText(t("conv.unsupported", fmt=fmt, status=info.export_status if info else "?")); return
        self.conv_out.setPlainText((t("conv.source_invalid") + "\n" if s["status"] == "SOURCE_INVALID" else "") +
                                   t("conv.done", status=s["status"], fidelity=s.get("roundtrip", {}).get("semanticFidelity", "—")) + f"\n{out}\n\n" +
                                   json.dumps(s, ensure_ascii=False, indent=2))
        self.goto("converter")

    def run_compare(self):
        a, b = self.cmp_left.currentData(), self.cmp_right.currentData()
        t, reg = self.tr, self.ctx.registry
        if not a or not b or (self.cmp_left.count() < 2 and self.cmp_rev_left.count() < 2):
            self.cmp_summary.setText(t("cmp.need_two")); fill(self.cmp_table, []); self._cmp_res = None; return
        left = reg.document_at(a, self.cmp_rev_left.currentData()) if self.cmp_rev_left.currentData() else reg.document(a)
        right = reg.document_at(b, self.cmp_rev_right.currentData()) if self.cmp_rev_right.currentData() else reg.document(b)
        ml, mr = self.cmp_mode_left.currentData(), self.cmp_mode_right.currentData()
        self._cmp_res = diff.compare(left, right, gdtf_defaults=self.cmp_defaults.isChecked(), mode_left=ml, mode_right=mr)
        self._show_cmp()

    def _show_cmp(self):
        res, t = self._cmp_res, self.tr
        if res is None:
            return
        n = len(res["differences"])
        head = t("cmp.summary", compared=res["compared"], diffs=n, fidelity=res["semanticFidelity"])
        if res["byState"]:
            head += "\n" + "  ".join(f"{t('diff.' + k)}: {v}" for k, v in sorted(res["byState"].items()))
        self.cmp_summary.setText(head + ("\n" + t("cmp.identical") if n == 0 else ""))
        rows = diff.filter_differences(res, self.cmp_state.currentData(), self.cmp_level.currentData())
        fill(self.cmp_table, [[d["path"], t("level." + d["level"]), t("diff." + d["state"]), d["left"], d["right"]] for d in rows])

    # ---------- command palette ----------
    def commands(self) -> list[tuple[str, callable]]:
        t, s = self.tr, self.ctx.settings
        cmds = [(t("nav." + k), (lambda k=k: self.goto(k))) for k in PAGES]
        cmds += [(t("palette.cmd.import"), self.import_gdtf), (t("manual.add"), lambda: self.add_manual(self.man_fixture.currentData() or self.selected_id())), (t("palette.cmd.validate_all"), self.validate_all),
                 (t("palette.cmd.theme"), lambda: self.change_setting("theme", "light" if s["theme"] == "dark" else "dark")),
                 (t("palette.cmd.language"), lambda: self.change_setting("language", "en" if s["language"] == "uk" else "uk")),
                 (t("palette.cmd.mode"), lambda: self.change_setting("mode", "engineering" if s["mode"] == "standard" else "standard"))]
        return cmds

    def open_palette(self):
        CommandPalette(self, self.tr, self.commands()).exec()
