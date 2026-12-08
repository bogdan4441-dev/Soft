"""Fixture inspector: tabs over a FixtureIR document + problems panel (double-click navigates)."""
from __future__ import annotations

import copy
import json

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from ..core import fixtureir as fir
from ..services import editing as ed
from ..validation import engine
from .widgets import fill, h1, make_table, muted, status_text


def report_text(tr, ir: dict, report: dict | None) -> str:
    md = ir["metadata"]
    lines = [f"{md.get('manufacturer','')} {md.get('model','')}", f"FixtureIR {ir['schemaVersion']}",
             f"{tr('ov.modes')}: {fir.mode_count(ir)}", ""]
    if report:
        lines.append(f"{tr('tab.validation')}: {report['status']}  {report['summary']}")
        for i in report["issues"]:
            lines.append(f"[{i['severity']}] {i['code']}: {tr.issue(i)}")
    return "\n".join(lines)


AUTOSAVE_MS = 15_000
META = Qt.UserRole


class AddChannelDialog(QDialog):
    def __init__(self, parent, tr, mode: str):
        super().__init__(parent)
        self.setWindowTitle(tr("edit.add.title", mode=mode))
        form = QFormLayout(self)
        self.offsets, self.attribute, self.name = QLineEdit(), QLineEdit("NoFeature"), QLineEdit()
        self.offsets.setPlaceholderText("1  |  1,2")
        form.addRow(tr("edit.col.offset"), self.offsets)
        form.addRow(tr("edit.col.attribute"), self.attribute)
        form.addRow(tr("col.name"), self.name)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self) -> tuple[str, str, str]:
        return self.offsets.text(), self.attribute.text(), self.name.text()


class FixtureDetail(QWidget):
    exportRequested = Signal(str)
    manualRequested = Signal(str)
    firmwareRequested = Signal(str)
    saved = Signal(str)

    def __init__(self, ctx):
        super().__init__()
        self.ctx, self.tr = ctx, ctx.tr
        self.fid: str | None = None
        self.ir: dict | None = None
        self.report: dict | None = None
        tr = self.tr
        root = QVBoxLayout(self)
        self.title = h1(tr("insp.select"))
        root.addWidget(self.title)
        bar = QHBoxLayout()
        self.btn_undo = QPushButton(tr("edit.undo")); self.btn_undo.clicked.connect(self.undo)
        self.btn_redo = QPushButton(tr("edit.redo")); self.btn_redo.clicked.connect(self.redo)
        self.btn_add = QPushButton(tr("edit.add")); self.btn_add.clicked.connect(self.add_channel)
        self.btn_del = QPushButton(tr("edit.delete")); self.btn_del.clicked.connect(self.delete_channel)
        self.btn_save = QPushButton(tr("edit.save")); self.btn_save.clicked.connect(self.save)
        self.btn_discard = QPushButton(tr("edit.discard")); self.btn_discard.clicked.connect(self.discard)
        self.btn_hist = QPushButton(tr("edit.history")); self.btn_hist.clicked.connect(self.show_history)
        for b in (self.btn_undo, self.btn_redo, self.btn_add, self.btn_del, self.btn_save, self.btn_discard, self.btn_hist):
            bar.addWidget(b)
        bar.addStretch()
        self.state_label = QLabel(); bar.addWidget(self.state_label)
        root.addLayout(bar)
        self.problem_label = QLabel(); root.addWidget(self.problem_label)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo, context=Qt.WidgetWithChildrenShortcut)
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._rendering = False
        self.dirty = False
        self.base_rev = 0
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(AUTOSAVE_MS)
        self.timer.timeout.connect(self.autosave)
        self.ask_restore = self._ask_restore   # injectable for tests
        self.ask_add = self._ask_add
        self.confirm = lambda title, text: QMessageBox.question(self, title, text) == QMessageBox.Yes
        split = QSplitter()
        root.addWidget(split, 1)
        self.tabs = QTabWidget()
        split.addWidget(self.tabs)

        self.overview = QPlainTextEdit(); self.overview.setReadOnly(True)
        self.modes = make_table([tr("col.name"), tr("col.footprints"), "Channels"])
        self.channels = make_table(["#", tr("col.name"), tr("edit.col.attribute"), tr("edit.col.offset"), "Resolution", "Break", "Mode"])
        self.functions = make_table(["#", tr("col.name"), "From", "To", "Mode"])
        for t in (self.modes, self.channels, self.functions):
            t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
            t.itemChanged.connect(self._cell_changed)
        self.wheels = make_table([tr("col.name"), "Slot", "Color"])
        self.geometry = make_table([tr("col.name"), "Type", "ID"])
        pix = QWidget(); pl = QVBoxLayout(pix)
        pl.addWidget(QLabel("⏳ " + tr("status.planned"))); pl.addWidget(muted(tr("planned.text"))); pl.addStretch()
        self.rdm = make_table(["Field", "Value"])
        self.evidence = make_table([tr("ev.col.where"), tr("col.name"), tr("ev.col.page"), "Method", tr("ev.col.note")])
        self.problems = make_table([tr("col.severity"), tr("col.code"), tr("col.message")])
        self.problems.cellDoubleClicked.connect(self._goto_issue)
        self.raw = QPlainTextEdit(); self.raw.setReadOnly(True)

        exp = QWidget(); el = QVBoxLayout(exp)
        self.btn_export = QPushButton(tr("btn.export")); self.btn_export.clicked.connect(lambda: self.fid and self.exportRequested.emit(self.fid))
        self.btn_copy = QPushButton(tr("btn.copy_report")); self.btn_copy.clicked.connect(self._copy)
        self.btn_manual = QPushButton(tr("manual.add")); self.btn_manual.clicked.connect(lambda: self.fid and self.manualRequested.emit(self.fid))
        self.btn_fw = QPushButton(tr("fw.button")); self.btn_fw.clicked.connect(lambda: self.fid and self.firmwareRequested.emit(self.fid))
        el.addWidget(self.btn_export); el.addWidget(self.btn_copy); el.addWidget(self.btn_manual); el.addWidget(self.btn_fw); el.addStretch()

        for w, k in [(self.overview, "tab.overview"), (self.modes, "tab.modes"), (self.channels, "tab.channels"),
                     (self.functions, "tab.functions"), (self.wheels, "tab.wheels"), (self.geometry, "tab.geometry"), (pix, "tab.pixels"),
                     (self.rdm, "tab.rdm"), (self.evidence, "ev.title"), (self.problems, "tab.validation"), (exp, "tab.export")]:
            self.tabs.addTab(w, tr(k))
        self.raw_index = self.tabs.addTab(self.raw, "FixtureIR JSON")  # Engineering mode only
        self.apply_mode()

    def apply_mode(self):
        self.tabs.setTabVisible(self.raw_index, self.ctx.settings["mode"] == "engineering")

    # ------------------------------------------------------------ loading
    def show_fixture(self, fid: str | None):
        self.flush()  # never lose pending edits of the fixture we are leaving
        self.fid = fid
        self._undo.clear(); self._redo.clear(); self.dirty = False; self.timer.stop()
        if not fid:
            self.ir = None; self.report = None
            self.title.setText(self.tr("insp.select")); self._update_bar(); return
        self.base_rev = self.ctx.registry.revision(fid)
        self.ir = self.ctx.registry.document(fid)
        self.report = self.ctx.registry.latest_report(fid)
        d = self.ctx.registry.draft(fid)
        if d and d["document"] != self.ir:
            if self.ask_restore(d):
                self.ir, self.dirty = d["document"], True
                self.report = engine.validate(self.ir)
            else:
                self.ctx.registry.discard_draft(fid)
        self._render()

    def _ask_restore(self, d: dict) -> bool:
        return QMessageBox.question(self, self.tr("edit.restore.title"),
                                    self.tr("edit.restore.text", saved=d["saved_at"], rev=d["base_revision"])) == QMessageBox.Yes

    def _ask_add(self, mode: str):
        dlg = AddChannelDialog(self, self.tr, mode)
        return dlg.values() if dlg.exec() == QDialog.Accepted else None

    # ------------------------------------------------------------ rendering
    def _render(self):
        self._rendering = True
        try:
            self._render_tables()
        finally:
            self._rendering = False
        self._fill_problems()
        self._update_bar()

    def _render_tables(self):
        tr, ir = self.tr, self.ir
        md = ir["metadata"]
        self.title.setText(f"{md['manufacturer']} — {md['model']}")
        row = self.ctx.db.conn.execute("SELECT * FROM fixtures WHERE id=?", (self.fid,)).fetchone()
        self.overview.setPlainText("\n".join([
            f"{tr('ov.manufacturer')}: {md['manufacturer']}", f"{tr('ov.model')}: {md['model']}",
            f"{tr('ov.modes')}: {fir.mode_count(ir)}", f"{tr('ov.state')}: {row['state']}",
            f"{tr('ov.source')}: {row['source_name']}", f"{tr('ov.sha')}: {row['source_sha256']}", "", tr("ov.evidence")]))
        modes = list(fir.iter_modes(ir))
        fill(self.modes, [[m["name"], m["footprint"], len(m["channels"])] for m in modes])
        for r, m in enumerate(modes):
            self.modes.item(r, 0).setData(META, m["name"])
            for c in (1, 2):
                self.modes.item(r, c).setFlags(self.modes.item(r, c).flags() & ~Qt.ItemIsEditable)  # footprint is derived
        idx = fir.index(ir)
        rows, meta = [], []
        for m in modes:
            for n, ch in enumerate(m["channels"], 1):
                lcs = [idx["logical"][i] for i in ch.get("logicalChannelIds", []) if i in idx["logical"]]
                attr = (lcs[0].get("attributeRef") if lcs else None) or ""
                name = ch.get("name") or attr or ch["id"]
                rows.append([n, name, attr, ",".join(map(str, ch["offset"])), ch["resolution"], ch["dmxBreak"], m["name"]])
                meta.append((m["name"], n, True))
                for k, off in enumerate(ch["offset"][1:], 1):  # fine channels are shown as read-only children
                    rows.append(["", tr("insp.fine", name=name) if k == 1 else f"↳ {name} (Fine {k})", "", off, "BIT_8", ch["dmxBreak"], m["name"]])
                    meta.append((m["name"], n, False))
        fill(self.channels, rows)
        for r, (mname, n, editable) in enumerate(meta):
            for c in range(7):
                it = self.channels.item(r, c)
                it.setData(META, (mname, n))
                if not editable or c not in (1, 2, 3):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
        frows, fmeta = [], []
        for m in modes:
            for n, ch in enumerate(m["channels"], 1):
                for _lc, fn in fir.channel_functions(ir, ch, idx):
                    frows.append([n, fn.get("name", fn["id"]), fn.get("dmxFrom", 0), fn.get("dmxTo", 0), m["name"]])
                    fmeta.append((m["name"], n, fn["id"]))
        fill(self.functions, frows)
        for r, mt in enumerate(fmeta):
            for c in range(5):
                it = self.functions.item(r, c)
                it.setData(META, mt)
                if c not in (2, 3):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
        pm = ir["physicalModel"]
        fill(self.wheels, [[w["name"], s.get("name", ""), s.get("color", "")] for w in pm["physicalWheels"] for s in w["slots"]])
        fill(self.geometry, [[g["name"], g["type"], g["id"]] for g in pm["geometries"]])
        rdm = ir.get("protocols", {}).get("rdm") or {}
        rrows = [["manufacturerId", f"0x{rdm['manufacturerId']:04X}"] if "manufacturerId" in rdm else None,
                 ["deviceModelId", f"0x{rdm['deviceModelId']:04X}"] if "deviceModelId" in rdm else None]
        for sv in rdm.get("softwareVersions", []):
            rrows.append(["softwareVersion", f"0x{sv['value']:08X}"])
            rrows += [[f"  personality 0x{p['value']:04X}", p["dmxModeRef"]] for p in sv.get("personalities", [])]
        fill(self.rdm, [r for r in rrows if r])
        evs = ir.get("provenance", {}).get("evidence", [])
        fill(self.evidence, [[f"{e.get('mode','')} / DMX {','.join(map(str, e.get('offset', [])))}", e.get("channel", ""),
                              e.get("page") if e.get("page") is not None else "—", e.get("method", ""), "; ".join(e.get("notes", []))]
                             for e in evs] or [[tr("ev.none"), "", "", "", ""]])
        self.raw.setPlainText(json.dumps(ir, ensure_ascii=False, indent=2))

    def _update_bar(self):
        has = self.ir is not None
        for b in (self.btn_add, self.btn_del, self.btn_hist):
            b.setEnabled(has)
        self.btn_undo.setEnabled(bool(self._undo)); self.btn_redo.setEnabled(bool(self._redo))
        self.btn_save.setEnabled(has and self.dirty); self.btn_discard.setEnabled(has and self.dirty)
        if not has:
            self.state_label.setText(""); self.problem_label.setText(""); return
        self.state_label.setText(self.tr("edit.dirty") if self.dirty else self.tr("edit.saved", rev=self.base_rev))
        s = (self.report or {}).get("summary", {})
        self.problem_label.setText(self.tr("edit.problems", errors=s.get("ERROR", 0), warnings=s.get("WARNING", 0)))

    # ------------------------------------------------------------ editing
    def _apply(self, fn, *args) -> bool:
        """Run one edit operation on the working copy. Invalid input never changes the document."""
        if self.ir is None:
            return False
        try:
            new = fn(self.ir, *args)
        except ed.EditError as exc:
            self.state_label.setText("✖ " + self.tr("edit.err." + exc.code, detail=exc.msg))
            self._render_tables_safe()
            return False
        if new == self.ir:
            return False
        self._undo.append(self.ir); self._redo.clear()
        self.ir, self.dirty = new, True
        self.report = engine.validate(self.ir)  # live validation of the working copy (not stored)
        self._render()
        self.timer.start()
        return True

    def _render_tables_safe(self):
        self._rendering = True
        try:
            self._render_tables()
        finally:
            self._rendering = False

    def _cell_changed(self, item):
        if self._rendering or self.ir is None:
            return
        meta, col, text = item.data(META), item.column(), item.text()
        t = item.tableWidget()
        if t is self.modes and col == 0:
            self._apply(ed.rename_mode, meta, text)
        elif t is self.channels and meta:
            mode, n = meta
            if col == 1:
                self._apply(ed.set_channel_name, mode, n, text)
            elif col == 2:
                self._apply(ed.set_channel_attribute, mode, n, text)
            elif col == 3:
                try:
                    offs = ed.parse_offsets(text)
                except ed.EditError as exc:
                    self.state_label.setText("✖ " + self.tr("edit.err." + exc.code, detail=exc.msg)); self._render_tables_safe(); return
                self._apply(ed.set_channel_offsets, mode, n, offs)
        elif t is self.functions and meta:
            mode, n, fid = meta
            row = item.row()
            try:
                lo, hi = int(self.functions.item(row, 2).text()), int(self.functions.item(row, 3).text())
            except ValueError:
                self.state_label.setText("✖ " + self.tr("edit.err.EDIT-006", detail="integer")); self._render_tables_safe(); return
            self._apply(ed.set_function_range, mode, n, fid, lo, hi)

    def _current_target(self) -> tuple[str, int] | None:
        r = self.channels.currentRow()
        if r >= 0 and self.channels.item(r, 1) and self.channels.item(r, 1).data(META):
            return self.channels.item(r, 1).data(META)
        modes = fir.mode_names(self.ir) if self.ir else []
        return (modes[0], 0) if modes else None

    def add_channel(self):
        tgt = self._current_target()
        if not tgt:
            return
        vals = self.ask_add(tgt[0])
        if not vals:
            return
        try:
            offs = ed.parse_offsets(vals[0])
        except ed.EditError as exc:
            self.state_label.setText("✖ " + self.tr("edit.err." + exc.code, detail=exc.msg)); return
        self._apply(ed.add_channel, tgt[0], offs, vals[1] or "NoFeature", vals[2])

    def delete_channel(self):
        tgt = self._current_target()
        if not tgt or tgt[1] == 0:
            return
        if self.confirm(self.tr("edit.delete"), self.tr("edit.confirm_delete", n=tgt[1], mode=tgt[0])):
            self._apply(ed.delete_channel, tgt[0], tgt[1])

    def undo(self):
        if self._undo:
            self._redo.append(self.ir); self.ir = self._undo.pop()
            self._after_history()

    def redo(self):
        if self._redo:
            self._undo.append(self.ir); self.ir = self._redo.pop()
            self._after_history()

    def _after_history(self):
        self.dirty = self.ir != self.ctx.registry.document_at(self.fid, self.base_rev) if self.fid else False
        self.report = engine.validate(self.ir)
        self._render()
        if self.dirty:
            self.timer.start()
        else:
            self.timer.stop(); self.ctx.registry.discard_draft(self.fid)

    # ------------------------------------------------------------ persistence
    def save(self) -> int | None:
        if not (self.fid and self.dirty and self.ir):
            return None
        base = self.ctx.registry.document_at(self.fid, self.base_rev)
        try:
            rev = self.ctx.registry.save_revision(self.fid, self.ir, note="edit", changes=ed.changes(base, self.ir))
        except ValueError as exc:
            QMessageBox.warning(self, self.tr("msg.error"), str(exc)); return None
        self.timer.stop()
        self._undo.clear(); self._redo.clear(); self.dirty = False
        self.base_rev = rev
        self.ir = self.ctx.registry.document(self.fid)
        self.report = self.ctx.registry.latest_report(self.fid)
        self._render()
        self.saved.emit(self.fid)
        return rev

    def discard(self):
        if self.fid and self.dirty and self.confirm(self.tr("edit.discard"), self.tr("edit.confirm_discard")):
            self.timer.stop(); self.ctx.registry.discard_draft(self.fid)
            self.dirty = False; self._undo.clear(); self._redo.clear()
            self.ir = self.ctx.registry.document(self.fid)
            self.report = self.ctx.registry.latest_report(self.fid)
            self._render()

    def autosave(self):
        """Crash recovery: the working copy goes to a draft row; the saved revision is untouched."""
        if self.fid and self.dirty and self.ir is not None:
            self.ctx.registry.save_draft(self.fid, self.ir, self.base_rev)

    def flush(self):
        self.timer.stop()
        self.autosave()

    def show_history(self):
        if not self.fid:
            return
        revs = self.ctx.registry.revisions(self.fid)
        dlg = QDialog(self); dlg.setWindowTitle(self.tr("edit.history"))
        lay = QVBoxLayout(dlg)
        t = make_table(["r", self.tr("col.modified"), "SHA-256", self.tr("col.notes")])
        fill(t, [[r["revision"], r["created_at"], r["sha256"][:12], r["note"]] for r in revs])
        lay.addWidget(t)
        b = QPushButton(self.tr("edit.revert"))
        def revert():
            row = t.currentRow()
            if row < 0 or self.dirty:
                return
            self.ctx.registry.revert_to(self.fid, revs[row]["revision"])
            dlg.accept(); self.show_fixture(self.fid); self.saved.emit(self.fid)
        b.clicked.connect(revert); lay.addWidget(b)
        self.history_dialog = dlg
        dlg.exec()

    def _fill_problems(self):
        issues = (self.report or {}).get("issues", [])
        if not issues:
            fill(self.problems, [["ⓘ", "—", self.tr("insp.no_problems")]]); return
        sym = {"ERROR": "✖", "WARNING": "⚠", "INFO": "ⓘ"}
        fill(self.problems, [[f"{sym[i['severity']]} {self.tr('sev.' + i['severity'])}", i["code"], self.tr.issue(i)] for i in issues])

    def _goto_issue(self, row, _col):
        issues = (self.report or {}).get("issues", [])
        if row >= len(issues):
            return
        i = issues[row]
        if i.get("channel"):
            self.tabs.setCurrentWidget(self.channels)
            for r in range(self.channels.rowCount()):
                if self.channels.item(r, 0).text() == str(i["channel"]) and self.channels.item(r, 6).text() == (i.get("mode") or ""):
                    self.channels.selectRow(r); break
        elif i.get("mode"):
            self.tabs.setCurrentWidget(self.modes)

    def _copy(self):
        from PySide6.QtGui import QGuiApplication
        if self.ir:
            QGuiApplication.clipboard().setText(report_text(self.tr, self.ir, self.report))
