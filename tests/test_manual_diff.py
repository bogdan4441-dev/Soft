import pytest

pytest.importorskip("reportlab")
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from blumaforge.core import diff
from blumaforge.services import manual_diff as md
from blumaforge.services.registry import FixtureRegistry

H = ["Channel", "Function", "Value", "Description"]


def pdf(path, modes):
    st = getSampleStyleSheet()
    flow = []
    for title, rows in modes:
        flow += [Paragraph(title, st["Heading2"]), Spacer(1, 6)]
        t = Table([H] + rows)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        flow += [t, Spacer(1, 24)]
    SimpleDocTemplate(str(path), pagesize=A4).build(flow)
    return path


V1 = [("DMX Mode 1 - 3 channels", [["1", "Dimmer", "0-255", "Intensity"], ["2", "Shutter", "0-9", "Closed"], ["", "", "10-255", "Strobe"],
                                   ["3", "Zoom", "0-255", "Narrow to wide"]])]
V2 = [("DMX Mode 1 - 4 channels", [["1", "Dimmer", "0-255", "Intensity"], ["2", "Shutter", "0-19", "Closed"], ["", "", "20-255", "Strobe"],
                                   ["3", "Focus", "0-255", ""], ["4", "Zoom", "0-255", "Narrow to wide"]]),
      ("DMX Mode 2 - 1 channel", [["1", "Dimmer", "0-255", ""]])]


def test_identical_manuals_have_no_changes(tmp_path):
    a = pdf(tmp_path / "a.pdf", V1)
    b = pdf(tmp_path / "b.pdf", V1)
    assert md.diff_manuals(a, b) == []


def test_detects_added_range_name_and_mode_changes(tmp_path):
    ch = md.diff_manuals(pdf(tmp_path / "a.pdf", V1), pdf(tmp_path / "b.pdf", V2))
    kinds = {(c.kind, c.channel) for c in ch}
    assert ("RANGE_CHANGED", "2") in kinds           # shutter 0-9 -> 0-19
    assert ("FOOTPRINT_CHANGED", "") in kinds         # 3 -> 4
    assert any(c.kind == "MODE_ADDED" for c in ch)
    assert md.summary(ch)["RANGE_CHANGED"] == 1
    rng = next(c for c in ch if c.kind == "RANGE_CHANGED")
    assert "0-9" in rng.old and "0-19" in rng.new


def test_candidates_level_logic_moved_added_removed_renamed():
    from blumaforge.services.pdf_extract import Candidate, ChannelDraft, Range
    def c(off, name, rng=((0, 255),)):
        return ChannelDraft([off] if isinstance(off, int) else list(off), name, ranges=[Range(a, b) for a, b in rng])
    old = [Candidate("Std", [c(1, "Dimmer"), c(2, "Zoom"), c(3, "Pan"), c(4, "Old")])]
    new = [Candidate("Std", [c(1, "Intensity"), c(3, "Zoom"), c((4, 5), "Pan"), c(6, "Fresh")])]
    kinds = {(x.kind, x.channel) for x in md.diff_candidates(old, new)}
    assert ("CHANNEL_MOVED", "2") in kinds       # Zoom 2 -> 3
    assert ("NAME_CHANGED", "1") in kinds
    assert ("CHANNEL_REMOVED", "4") in kinds or ("CHANNEL_ADDED", "6") in kinds
    assert ("CHANNEL_ADDED", "6") in kinds


def test_position_pairing_when_names_differ():
    from blumaforge.services.pdf_extract import Candidate, ChannelDraft
    old = [Candidate("Mode A", [ChannelDraft([1], "Dimmer")])]
    new = [Candidate("Standard", [ChannelDraft([1], "Dimmer"), ChannelDraft([2], "Strobe")])]
    ch = md.diff_candidates(old, new)
    assert [x.kind for x in ch] == ["FOOTPRINT_CHANGED", "CHANNEL_ADDED"]


def test_impact_analysis_points_at_ir_and_never_changes_it(tmp_path, db, corpus):
    r = FixtureRegistry(db)
    fid = r.import_gdtf(corpus["mover_rdm"])
    ir = r.document(fid)
    import copy
    snap = copy.deepcopy(ir)
    from blumaforge.services.pdf_extract import Candidate, ChannelDraft, Range
    old = [Candidate("Mover", [ChannelDraft([1, 2], "Pan", ranges=[Range(0, 65535)]), ChannelDraft([3, 4], "Tilt")])]
    new = [Candidate("Mover", [ChannelDraft([1, 2], "Pan", ranges=[Range(0, 32767)]), ChannelDraft([3, 4], "Tilt")])]
    ch = md.impact(md.diff_candidates(old, new), ir)
    assert ch[0].kind == "RANGE_CHANGED" and ch[0].impact == ["Mover / ch 1"]
    assert ir == snap and r.document(fid) == snap and r.revision(fid) == 1


def test_broken_pdf_raises_extraction_error(tmp_path):
    from blumaforge.services.pdf_extract import ExtractionError
    bad = tmp_path / "x.pdf"; bad.write_bytes(b"nope")
    with pytest.raises(ExtractionError):
        md.diff_manuals(bad, bad)


# ---------------------------------------------------------------- profile diff levels
def test_diff_levels_states_and_mode_compare(corpus):
    from blumaforge.adapters.gdtf import import_gdtf
    a, b = import_gdtf(corpus["multi_mode"]), import_gdtf(corpus["mover_rdm"])
    res = diff.compare(a, b)
    assert res["byState"] and res["byLevel"] and sum(res["byLevel"].values()) == len(res["differences"])
    assert all(d["level"] in diff.LEVELS for d in res["differences"])
    assert diff.filter_differences(res, state=diff.MISSING_RIGHT)
    names = [m["name"] for m in __import__("blumaforge.core.fixtureir", fromlist=["x"]).iter_modes(a)]
    assert len(names) >= 2
    same = diff.compare(a, a, mode_left=names[0], mode_right=names[0])
    assert same["differences"] == [] and same["compared"] > 0
    cross = diff.compare(a, a, mode_left=names[0], mode_right=names[1])
    assert cross["differences"]  # different modes of one fixture do differ


def test_fine_topology_level(corpus):
    from blumaforge.adapters.gdtf import import_gdtf
    from blumaforge.services import editing as ed
    a = import_gdtf(corpus["mover_rdm"])
    mname = a["variants"][0]["modes"][0]["name"]
    b = ed.set_channel_offsets(a, mname, 1, [1])
    res = diff.compare(a, b)
    assert {d["level"] for d in res["differences"]} >= {"FINE"}
