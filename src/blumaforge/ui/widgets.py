from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QFrame, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from .themes import SYMBOL


def status_text(tr, status: str) -> str:
    """Symbol + localized word: status never relies on color alone."""
    return f"{SYMBOL.get(status, '•')} {tr('status.' + status) if status in ('PASS','WARNING','ERROR','NOT_RUN') else status}"


def make_table(headers: list[str], stretch_last: bool = True) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    t.verticalHeader().setVisible(False)
    h = t.horizontalHeader()
    h.setSectionResizeMode(QHeaderView.ResizeToContents)  # set mode before stretching the last section
    h.setStretchLastSection(stretch_last)
    return t


def fill(table: QTableWidget, rows: list[list], pad: int = 28) -> None:
    table.setRowCount(0)
    for r in rows:
        i = table.rowCount()
        table.insertRow(i)
        for c, v in enumerate(r):
            it = QTableWidgetItem("" if v is None else str(v))
            it.setToolTip(it.text())
            table.setItem(i, c, it)
    table.resizeColumnsToContents()
    for c in range(table.columnCount() - 1):
        table.setColumnWidth(c, table.columnWidth(c) + pad)  # avoid elided text


def card(*children: QWidget) -> QFrame:
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    for c in children:
        lay.addWidget(c)
    return f


def h1(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("h1")
    return l


def muted(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("muted")
    l.setWordWrap(True)
    return l


def planned_page(tr, title: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.addWidget(h1(title))
    badge = QLabel("⏳ " + tr("status.planned"))
    badge.setObjectName("planned")
    lay.addWidget(badge)
    lay.addWidget(muted(tr("planned.text")))
    lay.addStretch()
    return w
