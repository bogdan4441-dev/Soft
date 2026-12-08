import json
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from blumaforge.app import create_context
from blumaforge.ui.main_window import PAGES, CommandPalette, MainWindow
from blumaforge.ui.themes import stylesheet


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, tmp_path):
    ctx = create_context({"BLUMAFORGE_HOME": str(tmp_path / "home")})
    w = MainWindow(ctx)
    yield w
    ctx.db.close()


def test_all_pages_present(win):
    assert [win.nav.item(i).data(Qt.UserRole) for i in range(win.nav.count())] == PAGES


def test_defaults_ua_dark(win):
    assert win.ctx.settings["language"] == "uk" and win.ctx.settings["theme"] == "dark"
    assert win.nav.item(0).text() == "Головна"


def test_discovery_is_honest_about_online_sources(win):
    from PySide6.QtWidgets import QLabel
    text = " ".join(l.text() for l in win.page_widgets["discovery"].findChildren(QLabel))
    assert "EXPERIMENTAL" in text and "Powered by GDTF" in text
    for name in ("MA Fixture Share", "Fixture.ID", "ChamSys Fixture Finder"):
        assert name in text                      # listed as NOT connected
    assert "GDTF Share" in text.split("Не підключено")[0]   # GDTF Share itself is not in the not-connected list
    assert not win.disc_share.isChecked()        # network is opt-in


def test_import_inspect_compare(win, corpus):
    a = win.import_gdtf(str(corpus["mover_rdm"]))
    b = win.import_gdtf(str(corpus["rgb"]))
    assert win.reg_table.rowCount() == 2
    win.open_inspector(a)
    assert "SynthMover" in win.inspector.title.text()
    assert win.inspector.channels.rowCount() >= 3
    texts = [win.inspector.channels.item(r, 1).text() for r in range(win.inspector.channels.rowCount())]
    assert any(t.startswith("↳") for t in texts)  # 16-bit fine channel is shown separately
    win.cmp_left.setCurrentIndex(win.cmp_left.findData(a))
    win.cmp_right.setCurrentIndex(win.cmp_right.findData(b))
    win.run_compare()
    assert win.cmp_table.rowCount() > 0 and "Порівняно" in win.cmp_summary.text()
    win.cmp_right.setCurrentIndex(win.cmp_right.findData(a))
    win.run_compare()
    assert win.cmp_table.rowCount() == 0 and "Семантичних відмінностей не знайдено" in win.cmp_summary.text()


def test_compare_needs_two(win, corpus):
    win.import_gdtf(str(corpus["rgb"]))
    win.run_compare()
    assert "щонайменше два" in win.cmp_summary.text()


def test_problem_double_click_navigates_to_channel(win, corpus):
    fid = win.import_gdtf(str(corpus["broken_overlap"]))
    win.open_inspector(fid)
    d = win.inspector
    row = next(r for r, i in enumerate(d.report["issues"]) if i["code"] == "DMX-001")
    d._goto_issue(row, 0)
    assert d.tabs.currentWidget() is d.channels and d.channels.currentRow() >= 0


def test_converter_refuses_planned_format(win, corpus):
    fid = win.import_gdtf(str(corpus["rgb"]))
    win.conv_target.setCurrentIndex(win.conv_target.findData("GRANDMA3_XML"))
    win.conv_fixture.setCurrentIndex(win.conv_fixture.findData(fid))
    win.run_conversion()
    assert "не підтримується" in win.conv_out.toPlainText() and "PLANNED" in win.conv_out.toPlainText()


def test_converter_gdtf_roundtrip(win, corpus):
    fid = win.import_gdtf(str(corpus["rgb"]))
    win.conv_target.setCurrentIndex(win.conv_target.findData("GDTF"))
    win.conv_fixture.setCurrentIndex(win.conv_fixture.findData(fid))
    win.run_conversion()
    assert "Готово" in win.conv_out.toPlainText()


def test_engineering_mode_and_density(win, corpus):
    win.import_gdtf(str(corpus["rgb"]))
    base = win.reg_table.columnCount()
    assert not win.inspector.tabs.isTabVisible(win.inspector.raw_index)
    win.change_setting("mode", "engineering")
    assert win.reg_table.columnCount() > base and win.inspector.tabs.isTabVisible(win.inspector.raw_index)
    win.change_setting("mode", "standard")
    assert win.reg_table.columnCount() == base and not win.inspector.tabs.isTabVisible(win.inspector.raw_index)
    win.change_setting("density", "dense")
    assert win.ctx.settings["density"] == "dense"


def test_palette_filters_and_runs(win):
    p = CommandPalette(win, win.tr, win.commands())
    n = p.list.count()
    p.edit.setText("порівн")
    assert 0 < p.list.count() < n
    p.run_selected()
    assert win.stack.currentWidget() is win.page_widgets["compare"]
    p.edit.setText("zzzz")
    assert p.list.item(0).text() == win.tr("palette.none")


def test_ctrl_k_opens_palette(win, monkeypatch):
    opened = []
    monkeypatch.setattr(CommandPalette, "exec", lambda self: opened.append(self) or 0)
    win.show()
    win.activateWindow()
    QTest.qWaitForWindowActive(win)
    QTest.keyClick(win, Qt.Key_K, Qt.ControlModifier)
    assert opened


def test_themes_have_all_palettes():
    for th in ("dark", "light", "system"):
        for c in ("standard", "high"):
            assert "QWidget" in stylesheet(th, "compact", c)


def test_self_test_subprocess(tmp_path):
    out = tmp_path / "r.json"
    r = subprocess.run([sys.executable, "-m", "blumaforge", "--self-test", str(out)], capture_output=True, text=True,
                       env={"PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parents[1] / "src"), "QT_QPA_PLATFORM": "offscreen", "PATH": ""})
    assert out.exists(), r.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["ok"], data


def test_manuals_page_add_open_remove(win, corpus, tmp_path):
    fid = win.import_gdtf(str(corpus["mover_rdm"]))
    pdf = tmp_path / "mover.pdf"; pdf.write_bytes(b"%PDF-1.7\n%%EOF\n")
    win.add_manual(fid, str(pdf))
    assert win.man_table.rowCount() == 1 and win.stack.currentWidget() is win.page_widgets["manuals"]
    win.man_table.selectRow(0)
    assert win._selected_manual()["file_name"] == "mover.pdf"
    win.ctx.registry.remove_manual(win._selected_manual()["id"]); win.refresh_manuals()
    assert win.man_table.rowCount() == 0


def test_manuals_page_is_not_planned_anymore(win):
    from PySide6.QtWidgets import QLabel
    assert not any("ЗАПЛАНОВАНО" in l.text() for l in win.page_widgets["manuals"].findChildren(QLabel))
    assert win.nav.item(PAGES.index("manuals")).text() == "Мануали"


# ---------- PDF channel extraction dialog ----------
def _table_pdf(path):
    pytest.importorskip("reportlab")
    from test_pdf_extract import make_table_pdf
    make_table_pdf(path)


def test_pdf_dialog_review_edit_and_create(win, corpus, tmp_path, monkeypatch):
    from blumaforge.ui.pdf_import_dialog import PdfImportDialog
    src = win.import_gdtf(str(corpus["rgb"]))
    pdf = tmp_path / "m.pdf"; _table_pdf(pdf)
    win.add_manual(src, str(pdf))
    m = win.ctx.registry.manuals(src)[0]
    dlg = PdfImportDialog(win, win.ctx, m, "Acme", "Spot 1")
    dlg.run_sync()
    assert len(dlg.candidates) == 2 and dlg.btn_create.isEnabled()
    dlg.list.setCurrentRow(0)
    assert dlg.table.rowCount() == 3 and dlg.table.item(1, 3).text().startswith("0-9")
    dlg.table.item(0, 1).setText("Master dimmer")       # user correction is stored in the draft
    assert dlg.candidates[0].channels[0].name == "Master dimmer"
    monkeypatch.setattr(PdfImportDialog, "confirm", lambda self: True)
    before = win.ctx.registry.rows()
    dlg.create()
    assert dlg.created_id and len(win.ctx.registry.rows()) == len(before) + 1
    row = next(r for r in win.ctx.registry.rows() if r.id == dlg.created_id)
    assert row.mode_count == 2 and row.state in ("VALIDATED", "ERROR") and row.source == "m.pdf"


def test_pdf_dialog_refuses_without_confirmation_or_names(win, corpus, tmp_path, monkeypatch):
    from blumaforge.ui.pdf_import_dialog import PdfImportDialog
    src = win.import_gdtf(str(corpus["rgb"]))
    pdf = tmp_path / "m.pdf"; _table_pdf(pdf)
    win.add_manual(src, str(pdf))
    dlg = PdfImportDialog(win, win.ctx, win.ctx.registry.manuals(src)[0], "", "")
    dlg.run_sync()
    shown = []
    monkeypatch.setattr("blumaforge.ui.pdf_import_dialog.QMessageBox.information", lambda *a, **k: shown.append(a))
    n = len(win.ctx.registry.rows())
    dlg.create()
    assert shown and len(win.ctx.registry.rows()) == n            # no names -> nothing created
    dlg.f_manufacturer.setText("A"); dlg.f_model.setText("B")
    monkeypatch.setattr(PdfImportDialog, "confirm", lambda self: False)
    dlg.create()
    assert dlg.created_id is None and len(win.ctx.registry.rows()) == n  # declined -> nothing created


def test_pdf_dialog_scanned_pdf_shows_message(win, corpus, tmp_path):
    pytest.importorskip("reportlab")
    from reportlab.pdfgen import canvas
    from blumaforge.ui.pdf_import_dialog import PdfImportDialog
    src = win.import_gdtf(str(corpus["rgb"]))
    pdf = tmp_path / "scan.pdf"; c = canvas.Canvas(str(pdf)); c.showPage(); c.save()
    win.add_manual(src, str(pdf))
    dlg = PdfImportDialog(win, win.ctx, win.ctx.registry.manuals(src)[0])
    dlg.run_sync()
    assert "OCR" in dlg.status.text() and not dlg.btn_create.isEnabled()


def test_extract_button_requires_selection(win, monkeypatch):
    shown = []
    monkeypatch.setattr("blumaforge.ui.main_window.QMessageBox.information", lambda *a, **k: shown.append(a))
    assert win.extract_from_manual() is None and shown



# ---------------------------------------------------------------- editor
@pytest.fixture
def ed_win(win, corpus):
    fid = win.ctx.registry.import_gdtf(corpus["mover_rdm"])
    det = win.inspector
    det.confirm = lambda *_: True
    det.show_fixture(fid)
    return win, det, fid


def _set(table, row, col, text):
    table.item(row, col).setText(text)


def test_edit_offset_undo_redo_save(ed_win):
    win, det, fid = ed_win
    reg = win.ctx.registry
    assert not det.dirty and det.btn_save.isEnabled() is False
    _set(det.channels, 0, 3, "1")  # Pan 16-bit -> 8-bit
    assert det.dirty and det.channels.item(0, 4).text() == "BIT_8"
    assert reg.revision(fid) == 1  # nothing stored until Save
    det.undo()
    assert not det.dirty and det.channels.item(0, 3).text() == "1,2"
    det.redo()
    assert det.dirty
    rev = det.save()
    assert rev == 2 and not det.dirty and reg.revision(fid) == 2
    assert reg.document(fid)["variants"][0]["modes"][0]["channels"][0]["offset"] == [1]


def test_invalid_input_is_rejected_without_change(ed_win):
    win, det, fid = ed_win
    before = det.ir
    for bad in ("0", "999", "1,1", "abc", ""):
        _set(det.channels, 0, 3, bad)
        assert det.ir == before and not det.dirty
        assert det.channels.item(0, 3).text() == "1,2"  # cell reverts
    _set(det.channels, 0, 2, "not valid!")
    assert det.ir == before


def test_live_validation_shows_conflict_and_save_state(ed_win):
    win, det, fid = ed_win
    n = det.channels.rowCount()
    r2 = next(r for r in range(n) if det.channels.item(r, 0).text() == "2")
    _set(det.channels, r2, 3, "1")  # collides with channel 1
    assert det.report["status"] == "ERROR" and "✖ 0" not in det.problem_label.text()
    codes = {i["code"] for i in det.report["issues"]}
    assert "DMX-001" in codes
    det.save()
    assert win.ctx.registry.latest_report(fid)["status"] == "ERROR"


def test_fine_rows_are_read_only(ed_win):
    win, det, fid = ed_win
    fine = [r for r in range(det.channels.rowCount()) if det.channels.item(r, 0).text() == ""]
    assert fine
    for r in fine:
        assert not det.channels.item(r, 3).flags() & Qt.ItemIsEditable


def test_autosave_draft_is_restored_after_restart(ed_win):
    win, det, fid = ed_win
    _set(det.modes, 0, 0, "Edited mode")
    det.autosave()
    assert win.ctx.registry.draft(fid) is not None
    from blumaforge.ui.fixture_detail import FixtureDetail
    det2 = FixtureDetail(win.ctx)
    det2.ask_restore = lambda d: True
    det2.show_fixture(fid)
    assert det2.dirty and det2.modes.item(0, 0).text() == "Edited mode"
    det3 = FixtureDetail(win.ctx)
    det3.ask_restore = lambda d: False
    det3.show_fixture(fid)
    assert not det3.dirty and win.ctx.registry.draft(fid) is None
    assert det3.modes.item(0, 0).text() != "Edited mode"


def test_switching_fixture_flushes_edits(ed_win, corpus):
    win, det, fid = ed_win
    _set(det.modes, 0, 0, "Pending")
    other = win.ctx.registry.import_gdtf(corpus["rgb"])
    det.show_fixture(other)
    assert win.ctx.registry.draft(fid)["document"]["variants"][0]["modes"][0]["name"] == "Pending"


def test_add_and_delete_channel(ed_win):
    win, det, fid = ed_win
    top = int(det.modes.item(0, 1).text())
    det.ask_add = lambda mode: (str(top + 1), "Strobe", "Shutter")
    n0 = len(det.ir["variants"][0]["modes"][0]["channels"])
    det.add_channel()
    chans = det.ir["variants"][0]["modes"][0]["channels"]
    assert len(chans) == n0 + 1 and det.dirty
    r = next(r for r in range(det.channels.rowCount()) if det.channels.item(r, 0).text() == str(n0 + 1))
    det.channels.selectRow(r)
    det.delete_channel()
    assert len(det.ir["variants"][0]["modes"][0]["channels"]) == n0


def test_function_range_edit_and_bad_range(ed_win):
    win, det, fid = ed_win
    before = det.ir
    _set(det.functions, 0, 3, "99999999")
    assert det.ir == before
    lo = int(det.functions.item(0, 2).text())
    _set(det.functions, 0, 3, str(lo + 1))
    assert det.dirty


def test_discard_and_history_revert(ed_win):
    win, det, fid = ed_win
    _set(det.modes, 0, 0, "Tmp")
    det.discard()
    assert not det.dirty and win.ctx.registry.draft(fid) is None
    _set(det.modes, 0, 0, "Second")
    det.save()
    win.ctx.registry.revert_to(fid, 1)
    det.show_fixture(fid)
    assert det.modes.item(0, 0).text() != "Second" and det.base_rev == 3


def test_problem_double_click_still_navigates(ed_win):
    win, det, fid = ed_win
    n = det.channels.rowCount()
    r2 = next(r for r in range(n) if det.channels.item(r, 0).text() == "2")
    _set(det.channels, r2, 3, "1")
    row = next(i for i, x in enumerate(det.report["issues"]) if x.get("channel"))
    det._goto_issue(row, 0)
    assert det.tabs.currentWidget() is det.channels and det.channels.currentRow() >= 0


def test_export_prompts_when_dirty(ed_win):
    win, det, fid = ed_win
    _set(det.modes, 0, 0, "ToExport")
    det.confirm = lambda *_: False
    win.export_fixture(fid)  # refused -> must not save or open a file dialog
    assert det.dirty and win.ctx.registry.revision(fid) == 1


def test_delete_open_fixture_clears_editor(ed_win, monkeypatch):
    win, det, fid = ed_win
    from PySide6.QtWidgets import QMessageBox
    _set(det.modes, 0, 0, "Doomed")
    win.refresh()
    win.reg_table.selectRow(win._row_ids.index(fid))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    win.delete_selected()
    assert det.fid is None and win.ctx.registry.draft(fid) is None


# ---------------------------------------------------------------- compare studio / manual diff
def test_compare_revisions_modes_and_filters(win, corpus):
    reg = win.ctx.registry
    fid = reg.import_gdtf(corpus["multi_mode"])
    from blumaforge.services import editing as ed
    ir = reg.document(fid)
    m0 = ir["variants"][0]["modes"][0]["name"]
    reg.save_revision(fid, ed.rename_mode(ir, m0, "Renamed"))
    win.refresh()
    win.cmp_left.setCurrentIndex(win.cmp_left.findData(fid)); win.cmp_right.setCurrentIndex(win.cmp_right.findData(fid))
    assert win.cmp_rev_left.count() == 2
    win.cmp_rev_left.setCurrentIndex(win.cmp_rev_left.findData(1)); win.cmp_rev_right.setCurrentIndex(win.cmp_rev_right.findData(2))
    win.run_compare()
    assert win.cmp_table.rowCount() > 0
    total = win.cmp_table.rowCount()
    win.cmp_state.setCurrentIndex(win.cmp_state.findData("MISSING_LEFT"))
    assert win.cmp_table.rowCount() <= total
    win.cmp_state.setCurrentIndex(0)
    # same revision on both sides is identical
    win.cmp_rev_right.setCurrentIndex(win.cmp_rev_right.findData(1))
    win.run_compare()
    assert win.cmp_table.rowCount() == 0
    # mode vs mode of the same revision
    win.cmp_mode_left.setCurrentIndex(1); win.cmp_mode_right.setCurrentIndex(2)
    win.run_compare()
    assert win.cmp_table.rowCount() > 0 and win.cmp_level.count() == 13


def test_manual_diff_dialog_reports_impact_and_audits(win, corpus, tmp_path):
    pytest.importorskip("reportlab")
    from test_manual_diff import V1, V2, pdf
    from blumaforge.ui.manual_diff_dialog import ManualDiffDialog
    reg = win.ctx.registry
    fid = reg.import_gdtf(corpus["multi_mode"])
    reg.add_manual(fid, pdf(tmp_path / "v1.pdf", V1))
    reg.add_manual(fid, pdf(tmp_path / "v2.pdf", V2))
    win.refresh(); win.man_fixture.setCurrentIndex(win.man_fixture.findData(fid)); win.refresh_manuals()
    assert len(win._man_rows) == 2
    made = {}
    def factory(parent, ctx, f, a, b):
        d = ManualDiffDialog(parent, ctx, f, a, b); d.start = d.run_sync; d.exec = lambda: None; made["d"] = d; return d
    win.man_table.selectAll()
    win.diff_manuals(factory)
    d = made["d"]
    assert d.old["file_name"] == "v1.pdf" and d.changes and d.table.rowCount() == len(d.changes)
    assert any(r["action"] == "manual.diff" for r in map(dict, win.ctx.db.conn.execute("SELECT action FROM audit_events")))
    assert reg.revision(fid) == 1  # the fixture itself is untouched


def test_manual_diff_needs_two_selected(win, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    assert win.diff_manuals() is None and shown


def test_discovery_page_flow(win, corpus, tmp_path):
    import shutil
    reg = win.ctx.registry
    a = reg.import_gdtf(corpus["mover_rdm"])
    reg.import_gdtf(corpus["multi_mode"])
    shutil.copy(corpus["mover_rdm"], win.ctx.paths.library / "copy.gdtf")
    (win.ctx.paths.library / "broken.gdtf").write_bytes(b"zzz")
    win.refresh()
    win.disc_fixture.setCurrentIndex(win.disc_fixture.findData(a))
    win.run_discovery()
    assert win.disc_table.rowCount() >= 1 and "Знайдено кандидатів" in win.disc_summary.text() and "Пропущено" in win.disc_summary.text()
    assert win.disc_table.item(0, 8).text() == "UNKNOWN"
    win.disc_table.selectRow(0)
    res = None
    win.disc_dialog = None
    from PySide6.QtWidgets import QDialog
    import pytest as _p
    mp = _p.MonkeyPatch(); mp.setattr(QDialog, "exec", lambda self: 0)
    try:
        res = win.disc_compare()
    finally:
        mp.undo()
    assert res is not None
    win._disc_act("evidence")
    assert win._disc_rows[0]["status"] == "EVIDENCE"
    n = len(reg.rows())
    win._disc_act("import")
    assert len(reg.rows()) == n + 1 and reg.revision(a) == 1


def _fake_share(corpus):
    from test_gdtf_share import FakeShare
    files = {1: corpus["mover_rdm"].read_bytes()}
    listing = [{"rid": 1, "fixture": "SynthMover", "manufacturer": "Synthetic", "revision": "r1", "uploader": "Manuf.", "modes": [{"name": "Mover", "dmxfootprint": 4}]}]
    return FakeShare(files, listing)


def test_online_discovery_flow(win, corpus, tmp_path):
    from blumaforge.services import gdtf_share as gs
    fake = _fake_share(corpus)
    reg = win.ctx.registry
    a = reg.import_gdtf(corpus["mover_rdm"]); win.refresh()
    win.disc_fixture.setCurrentIndex(win.disc_fixture.findData(a))
    win.share_sync = True
    win.make_share_client = lambda u, p: gs.GdtfShareClient(u, p, transport=fake, cache_dir=tmp_path / "c")
    win.ask_credentials = lambda: ("bob", "pw")
    win.disc_registry.setChecked(False); win.disc_library.setChecked(False); win.disc_share.setChecked(True)
    win.disc_threshold.setValue(0.5)
    win.run_discovery()
    assert win.disc_table.rowCount() == 1
    row = [win.disc_table.item(0, c).text() for c in range(win.disc_table.columnCount())]
    assert "VERIFIED_OFFICIAL_LIBRARY" in row and "канали + режими" in row
    assert win.ctx.settings["gdtf_share_user"] == "bob"
    saved = (win.ctx.paths.roaming / "settings.json").read_text(encoding="utf-8")
    assert "pw" not in saved and '"gdtf_share_user": "bob"' in saved   # the password never reaches disk
    win.disc_table.selectRow(0)
    n = len(reg.rows())
    win._disc_act("import")
    assert len(reg.rows()) == n + 1


def test_online_login_refused_and_offline_degrade_gracefully(win, corpus, tmp_path):
    from blumaforge.services import gdtf_share as gs
    fake = _fake_share(corpus)
    fake.password = "different"
    a = win.ctx.registry.import_gdtf(corpus["mover_rdm"]); win.refresh()
    win.disc_fixture.setCurrentIndex(win.disc_fixture.findData(a))
    win.share_sync = True
    win.make_share_client = lambda u, p: gs.GdtfShareClient(u, p, transport=fake, cache_dir=tmp_path / "c")
    win.ask_credentials = lambda: ("bob", "pw")
    win.disc_share.setChecked(True)
    win.run_discovery()
    assert "вхід відхилено" in win.disc_summary.text() and win.share_client is None   # will ask again
    fake.password = "pw"; fake.fail_net = True
    win.run_discovery()
    assert "немає зв'язку" in win.disc_summary.text()
    # cancelling the sign-in dialog turns the online source off and still searches locally
    win.share_client = None
    win.ask_credentials = lambda: None
    win.run_discovery()
    assert not win.disc_share.isChecked()


def test_firmware_dialog_and_evidence_tab(win, corpus):
    fid = win.ctx.registry.import_gdtf(corpus["mover_rdm"]); win.refresh()
    dlg = win.open_firmware(fid, dialog_factory=lambda p, c, f, ir: __import__("blumaforge.ui.firmware_dialog", fromlist=["x"]).FirmwareDialog(p, c, f, ir))
    answers = iter([{"version": "1.0", "released": "", "evidence": "man", "modes": ["Standard"]},
                    {"version": "2.0", "released": "", "evidence": "", "modes": None}])
    dlg.ask_version = lambda cur: next(answers)
    dlg.add(); dlg.add()
    assert dlg.table.rowCount() == 2 and "невідомо" in dlg.table.item(1, 2).text()
    dlg.cmp_a.setCurrentIndex(0); dlg.cmp_b.setCurrentIndex(1); dlg.compare()
    assert "2.0" in dlg.result.text() and "невідомо" in dlg.result.text()
    win.inspector.show_fixture(fid)
    assert win.inspector.evidence.rowCount() == 1   # "no evidence" placeholder for a GDTF fixture


def test_new_fixture_from_pdf_with_empty_registry(win, tmp_path, monkeypatch):
    from blumaforge.ui.pdf_import_dialog import PdfImportDialog
    assert win.ctx.registry.rows() == []          # no fixture exists: nothing to attach the PDF to
    pdf = tmp_path / "scratch.pdf"; _table_pdf(pdf)
    monkeypatch.setattr(PdfImportDialog, "confirm", lambda self: True)
    made = {}

    def factory(parent, ctx, manual, man, mod):
        d = PdfImportDialog(parent, ctx, manual, "Acme", "Scratch 1")
        d.run_sync(); d.exec = lambda: d.create(); made["d"] = d
        return d
    fid = win.new_from_pdf(str(pdf), dialog_factory=factory)
    assert fid and [r.id for r in win.ctx.registry.rows()] == [fid]
    assert [m["file_name"] for m in win.ctx.registry.manuals(fid)] == ["scratch.pdf"]   # the PDF is now the new fixture's manual
    ir = win.ctx.registry.document(fid)
    assert ir["provenance"]["evidence"] and ir["metadata"]["manufacturer"] == "Acme"


def test_new_fixture_from_non_pdf_is_refused(win, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    bad = tmp_path / "x.pdf"; bad.write_bytes(b"not a pdf")
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a))
    assert win.new_from_pdf(str(bad)) is None and shown and win.ctx.registry.rows() == []


def test_ai_buttons_in_import_dialog(win, tmp_path, monkeypatch):
    from blumaforge.ui.pdf_import_dialog import PdfImportDialog
    from test_ai_analyzer import FakeApi, GOOD
    from blumaforge.services import ai_analyzer as ai
    src = tmp_path / "t.csv"; src.write_text("Channel;Function;DMX value\n1;Dimmer;0-255\n2;Pan;0-255\n", encoding="utf-8")
    dlg = PdfImportDialog(win, win.ctx, {"id": None, "file_name": "t.csv", "stored_path": str(src), "sha256": "", "fid": None}, "A", "B")
    dlg.run_sync(); dlg.ai_sync = True
    dlg.ask_ai = lambda what: None                       # consent declined: nothing is sent
    api = FakeApi(GOOD)
    dlg.make_analyzer = lambda c: ai.AiAnalyzer(c["key"], c["model"], transport=api)
    dlg.ai_extract(); assert api.calls == [] and len(dlg.candidates) == 1
    dlg.ask_ai = lambda what: {"provider": "cloud", "key": "sk-test", "model": "claude-sonnet-5-5", "url": ""}
    dlg.ai_extract()
    assert len(api.calls) == 1 and len(dlg.candidates) == 2 and dlg.candidates[1].ai
    assert dlg.list.item(1).checkState() != Qt.Checked and "🤖" in dlg.list.item(1).text()   # AI proposals are opt-in
    api.payload = {"findings": [{"channel": 1, "severity": "warning", "message": "check range"}]}
    dlg.list.setCurrentRow(1); dlg.ai_review()
    assert "AI-REVIEW [warning] ch1" in dlg.warn.toPlainText()
    api.status = 401; dlg.ai_review()
    assert "✖" in dlg.status.text() and dlg._ai_key is None      # a refused key is forgotten


def test_ai_dialog_local_provider_path(win, tmp_path):
    from blumaforge.ui.pdf_import_dialog import PdfImportDialog
    from blumaforge.services import ai_analyzer as ai
    from test_ai_analyzer import FakeApi, GOOD
    src = tmp_path / "t.csv"; src.write_text("Channel;Function;DMX value\n1;Dimmer;0-255\n", encoding="utf-8")
    dlg = PdfImportDialog(win, win.ctx, {"id": None, "file_name": "t.csv", "stored_path": str(src), "sha256": "", "fid": None}, "A", "B")
    dlg.run_sync(); dlg.ai_sync = True
    api = FakeApi(None)
    api.request = lambda headers, body: (200, json.dumps({"choices": [{"message": {"content": json.dumps(GOOD)}}]}).encode())
    dlg.make_analyzer = lambda c: ai.AiAnalyzer.local_model(c["model"], c["url"], transport=api)
    dlg.ask_ai = lambda what: {"provider": "local", "url": "http://127.0.0.1:11434", "model": "qwen2.5:7b", "key": ""}
    dlg.ai_extract()
    assert len(dlg.candidates) == 2 and dlg.candidates[1].ai and dlg._ai_key is None   # no key was ever needed or kept
