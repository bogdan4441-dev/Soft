"""Firmware Registry dialog: versions of one fixture, explicit mode availability, A<->B comparison."""
from __future__ import annotations

from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout)

from ..services.firmware import FirmwareError
from .widgets import fill, make_table, muted


class FirmwareDialog(QDialog):
    def __init__(self, parent, ctx, fid: str, ir: dict):
        super().__init__(parent)
        self.ctx, self.tr, self.fid, self.ir = ctx, ctx.tr, fid, ir
        t = self.tr
        self.fw = ctx.firmware
        self.setWindowTitle(t("fw.title")); self.resize(860, 520)
        root = QVBoxLayout(self)
        root.addWidget(muted(t("fw.rule")))
        self.table = make_table([t("fw.version"), t("fw.released"), t("fw.modes"), t("fw.evidence")])
        root.addWidget(self.table, 1)
        bar = QHBoxLayout()
        self.btn_add = QPushButton(t("fw.add")); self.btn_add.clicked.connect(self.add)
        self.btn_edit = QPushButton(t("fw.edit")); self.btn_edit.clicked.connect(self.edit)
        self.btn_del = QPushButton(t("fw.remove")); self.btn_del.clicked.connect(self.remove)
        for b in (self.btn_add, self.btn_edit, self.btn_del):
            bar.addWidget(b)
        bar.addStretch(); root.addLayout(bar)
        cmp_bar = QHBoxLayout()
        self.cmp_a, self.cmp_b = QComboBox(), QComboBox()
        self.btn_cmp = QPushButton(t("fw.compare")); self.btn_cmp.clicked.connect(self.compare)
        for w in (QLabel("A"), self.cmp_a, QLabel("B"), self.cmp_b, self.btn_cmp):
            cmp_bar.addWidget(w)
        cmp_bar.addStretch(); root.addLayout(cmp_bar)
        self.result = QLabel(""); self.result.setWordWrap(True); root.addWidget(self.result)
        # tests replace this to avoid modal dialogs
        self.ask_version = self._ask_version
        self.reload()

    def ir_modes(self) -> list[str]:
        return [m["name"] for v in self.ir.get("variants", []) for m in v.get("modes", [])]

    def reload(self) -> None:
        t = self.tr
        self.rows = self.fw.versions(self.fid)
        fill(self.table, [[v["version"], v["released"],
                           (", ".join(v["modes"]) or "—") if v["modes_known"] else t("fw.unknown"),
                           v["evidence"]] for v in self.rows])
        for c in (self.cmp_a, self.cmp_b):
            c.clear()
            for v in self.rows:
                c.addItem(v["version"], v["version"])
        if len(self.rows) > 1:
            self.cmp_b.setCurrentIndex(len(self.rows) - 1)

    def selected(self) -> str | None:
        i = self.table.currentRow()
        return self.rows[i]["version"] if 0 <= i < len(self.rows) else None

    def _ask_version(self, current: dict | None):
        """Returns dict(version, released, modes|None, evidence, notes) or None when cancelled."""
        t = self.tr
        d = QDialog(self); d.setWindowTitle(t("fw.add")); form = QFormLayout(d)
        ver, rel, ev = QLineEdit(), QLineEdit(), QLineEdit()
        modes = QLineEdit()
        known = QComboBox(); known.addItem(t("fw.modes_known"), True); known.addItem(t("fw.unknown"), False)
        if current:
            ver.setText(current["version"]); ver.setEnabled(False); rel.setText(current["released"]); ev.setText(current["evidence"])
            modes.setText(", ".join(current["modes"])); known.setCurrentIndex(0 if current["modes_known"] else 1)
        else:
            modes.setText(", ".join(self.ir_modes())); known.setCurrentIndex(1)
        form.addRow(t("fw.version"), ver); form.addRow(t("fw.released"), rel)
        form.addRow(t("fw.modes_state"), known); form.addRow(t("fw.modes"), modes); form.addRow(t("fw.evidence"), ev)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(d.accept); bb.rejected.connect(d.reject)
        form.addRow(bb)
        if not d.exec():
            return None
        return {"version": ver.text(), "released": rel.text(), "evidence": ev.text(),
                "modes": [m.strip() for m in modes.text().split(",")] if known.currentData() else None}

    def _warn(self, exc: Exception) -> None:
        self.result.setText("✖ " + str(exc))

    def add(self) -> None:
        data = self.ask_version(None)
        if not data:
            return
        try:
            self.fw.add(self.fid, data["version"], modes=data["modes"], released=data["released"], evidence=data["evidence"])
        except FirmwareError as exc:
            return self._warn(exc)
        self.result.setText(""); self.reload()

    def edit(self) -> None:
        v = self.selected()
        if not v:
            return
        data = self.ask_version(self.fw.get(self.fid, v))
        if not data:
            return
        self.fw.update(self.fid, v, modes=data["modes"], released=data["released"], evidence=data["evidence"])
        self.reload()

    def remove(self) -> None:
        v = self.selected()
        if v:
            self.fw.remove(self.fid, v); self.reload()

    def compare(self) -> None:
        t = self.tr
        a, b = self.cmp_a.currentData(), self.cmp_b.currentData()
        if not a or not b or a == b:
            self.result.setText(t("fw.need_two")); return
        r = self.fw.compare(self.fid, a, b)
        if r["status"] == "UNKNOWN":
            self.result.setText(t("fw.cmp_unknown", versions=", ".join(r["unknown"])))
            return
        self.result.setText(t("fw.cmp_result", a=a, b=b, added=", ".join(r["added"]) or "—",
                              removed=", ".join(r["removed"]) or "—", common=", ".join(r["common"]) or "—"))
