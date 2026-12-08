import pytest

pytest.importorskip("pdfplumber")
pytest.importorskip("reportlab")
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.platypus import SimpleDocTemplate, Spacer, Paragraph, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet

from blumaforge.adapters.gdtf import export_gdtf, import_gdtf
from blumaforge.services import pdf_extract as px
from blumaforge.services.pdf_import import build_fixtureir, create_fixture_from_pdf
from blumaforge.services.registry import FixtureRegistry
from blumaforge.validation.engine import validate


# ---------- primitives ----------
@pytest.mark.parametrize("text,expected", [("1", [1]), ("01", [1]), ("1-2", [1, 2]), ("1/2", [1, 2]), ("1 + 2", [1, 2]), ("CH 3", [3]),
                                           ("5-9", None), ("0", None), ("abc", None), ("513", None), ("3-2", None)])
def test_parse_channel_spec(text, expected):
    assert px.parse_channel_spec(text) == expected


@pytest.mark.parametrize("text,expected", [("0-255", (0, 255)), ("0 – 9", (0, 9)), ("000~009", (0, 9)), ("12 to 20", (12, 20)),
                                           ("7", (7, 7)), ("50%", None), ("9-3", None), ("1.5-2", None)])
def test_parse_range(text, expected):
    assert px.parse_range(text) == expected


def test_ranges_text_roundtrip():
    r = [px.Range(0, 9, "Off"), px.Range(10, 255, "Strobe")]
    assert px.parse_ranges_text(px.format_ranges(r)) == r
    with pytest.raises(ValueError):
        px.parse_ranges_text("0-x:bad")


def test_attribute_guess_uses_word_boundaries():
    assert px.guess_attribute("Pan Fine") == ("Pan", True)
    assert px.guess_attribute("Dimmer") == ("Dimmer", True)
    assert px.guess_attribute("Expand")[1] is False  # must not match 'pan'
    assert px.guess_attribute("Speed of motion") == ("SpeedOfMotion", False)


# ---------- table / line interpretation ----------
TABLE = [["Channel", "Function", "Value", "Description"],
         ["1", "Dimmer", "0-255", "0-100%"],
         ["2", "Shutter", "0-9", "Closed"], ["", "", "10-255", "Strobe slow-fast"],
         ["3-4", "Pan", "0-255", ""], ]


def test_table_with_merged_cells_and_16bit():
    ch = px.rows_to_channels(TABLE)
    assert [c.offsets for c in ch] == [[1], [2], [3, 4]]
    assert [(r.lo, r.hi) for r in ch[1].ranges] == [(0, 9), (10, 255)]
    assert ch[1].ranges[1].label.startswith("Strobe")


def test_table_without_header_is_inferred():
    ch = px.rows_to_channels([["1", "Dimmer", "0-255"], ["2", "Zoom", "0-255"]])
    assert [c.name for c in ch] == ["Dimmer", "Zoom"] and ch[0].ranges


def test_lines_fallback_distinguishes_channels_and_ranges():
    lines = ["1 Dimmer", "0-255 Intensity", "2 Shutter", "0-9 Closed", "10-255 Strobe", "3 Pan"]
    ch = px.lines_to_channels(lines)
    assert [(c.offsets, c.name) for c in ch] == [([1], "Dimmer"), ([2], "Shutter"), ([3], "Pan")]
    assert len(ch[1].ranges) == 2 and ch[0].ranges[0].label == "Intensity"


def test_fine_channels_are_merged_and_modes_split():
    ch = [px.ChannelDraft([1], "Pan", page=1), px.ChannelDraft([2], "Pan Fine", page=1), px.ChannelDraft([3], "Dimmer", page=1),
          px.ChannelDraft([1], "Dimmer", page=2), px.ChannelDraft([2], "Zoom", page=2)]
    cands = px.split_candidates(ch, {1: "Mode 1 - 3 ch", 2: "Mode 2 - 2 ch"})
    assert [c.name for c in cands] == ["Mode 1 - 3 ch", "Mode 2 - 2 ch"]
    assert cands[0].channels[0].offsets == [1, 2] and cands[0].channels[0].bits == 16 and len(cands[0].channels) == 2
    assert cands[0].footprint == 3 and any("PDF-MERGE-FINE" in n for n in cands[0].channels[0].notes)


def test_gaps_produce_warning():
    cands = px.split_candidates([px.ChannelDraft([1], "A"), px.ChannelDraft([3], "B")])
    assert any("PDF-GAPS" in w for w in cands[0].warnings)


# ---------- real PDFs ----------
def make_table_pdf(path):
    doc = SimpleDocTemplate(str(path), pagesize=A4)
    st = getSampleStyleSheet()
    flow = []
    for title, rows in (("DMX Mode 1 - 3 channels", [["Channel", "Function", "Value", "Description"], ["1", "Dimmer", "0-255", "Intensity"],
                                                       ["2", "Shutter", "0-9", "Closed"], ["", "", "10-255", "Strobe"], ["3", "Zoom", "0-255", "Narrow to wide"]]),
                        ("DMX Mode 2 - 4 channels", [["Channel", "Function", "Value", "Description"], ["1-2", "Pan", "0-255", "Pan 16 bit"],
                                                       ["3", "Tilt", "0-255", ""], ["4", "Dimmer", "0-255", ""]])):
        flow += [Paragraph(title, st["Heading2"]), Spacer(1, 6)]
        t = Table(rows)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        flow += [t, Spacer(1, 24)]
    doc.build(flow)


def make_text_pdf(path):
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for line in ["DMX channel list - 3CH mode", "1 Dimmer", "0-255 Intensity", "2 Shutter", "0-9 Closed", "10-255 Strobe", "3 Pan"]:
        c.drawString(60, y, line); y -= 18
    c.save()


def test_extracts_two_modes_from_ruled_tables(tmp_path):
    p = tmp_path / "t.pdf"; make_table_pdf(p)
    cands = px.extract(p)
    assert len(cands) == 2
    assert [len(c.channels) for c in cands] == [3, 3]
    m2 = cands[1]
    assert m2.channels[0].offsets == [1, 2] and m2.channels[0].attribute == "Pan"
    assert [(r.lo, r.hi) for r in cands[0].channels[1].ranges] == [(0, 9), (10, 255)]
    assert any("PDF-EXTRACT-001" in w for w in cands[0].warnings)


def test_extracts_from_borderless_text(tmp_path):
    p = tmp_path / "x.pdf"; make_text_pdf(p)
    cands = px.extract(p)
    assert len(cands) == 1 and [c.name for c in cands[0].channels] == ["Dimmer", "Shutter", "Pan"]
    assert len(cands[0].channels[1].ranges) == 2


def test_scanned_or_blank_pdf_is_refused(tmp_path):
    p = tmp_path / "blank.pdf"
    c = canvas.Canvas(str(p)); c.showPage(); c.save()
    with pytest.raises(px.ExtractionError) as e:
        px.extract(p)
    assert e.value.code == "PDF-NO-TEXT"


def test_broken_file_is_refused(tmp_path):
    p = tmp_path / "bad.pdf"; p.write_bytes(b"%PDF-1.4 garbage")
    with pytest.raises(px.ExtractionError):
        px.extract(p)


def test_cancel_returns_nothing(tmp_path):
    p = tmp_path / "t.pdf"; make_table_pdf(p)
    assert px.extract(p, progress=lambda d, t: False) == []


# ---------- FixtureIR build ----------
def drafts(tmp_path):
    p = tmp_path / "t.pdf"; make_table_pdf(p)
    return px.extract(p)


def test_build_ir_is_valid_marked_and_exportable(tmp_path):
    c = drafts(tmp_path)
    ir = build_fixtureir("Acme", "Spot 1", [(m.name, m.channels) for m in c], source_name="t.pdf", source_sha256="a" * 64)
    rep = validate(ir)
    assert rep["summary"]["ERROR"] == 0, rep["issues"]
    assert ir["metadata"]["sourceFormat"] == "PDF_MANUAL" and ir["provenance"]["sources"][0]["format"] == "PDF_MANUAL"
    assert any(i["code"] == "IMPORT-001" and "heuristically" in i["message"] for i in rep["issues"])
    out = tmp_path / "o.gdtf"; export_gdtf(ir, out)
    back = import_gdtf(out)
    assert [len(m["channels"]) for m in back["variants"][0]["modes"]] == [3, 3]


def test_16bit_ranges_are_scaled(tmp_path):
    ch = px.ChannelDraft([1, 2], "Pan", ranges=[px.Range(0, 127, "Left"), px.Range(128, 255, "Right")])
    ch.attribute = "Pan"
    ir = build_fixtureir("A", "B", [("M", [ch])], source_name="x", source_sha256="b" * 64)
    fns = ir["runtimeModel"]["channelFunctions"]
    assert [(f["dmxFrom"], f["dmxTo"]) for f in fns] == [(0, 32767), (32768, 65535)]
    assert validate(ir)["summary"]["ERROR"] == 0


def test_duplicate_mode_names_are_made_unique():
    a = px.ChannelDraft([1], "Dimmer"); a.attribute = "Dimmer"
    ir = build_fixtureir("A", "B", [("Mode", [a]), ("Mode", [px.ChannelDraft([1], "Zoom")])], source_name="x", source_sha256="c" * 64)
    names = [m["name"] for m in ir["variants"][0]["modes"]]
    assert len(set(names)) == 2


def test_empty_import_rejected():
    with pytest.raises(ValueError, match="PDF-IMPORT-001"):
        build_fixtureir("A", "B", [("M", [])], source_name="x", source_sha256="d" * 64)


# ---------- registry integration ----------
def test_create_fixture_from_pdf_never_certifies(db, corpus, tmp_path):
    reg = FixtureRegistry(db, manuals_dir=tmp_path / "M")
    src = reg.import_gdtf(corpus["rgb"])
    pdf = tmp_path / "t.pdf"; make_table_pdf(pdf)
    mid = reg.add_manual(src, pdf)
    cands = px.extract(pdf)
    fid = create_fixture_from_pdf(reg, mid, "Acme", "Spot 1", [(c.name, c.channels) for c in cands])
    row = next(r for r in reg.rows() if r.id == fid)
    assert row.state in ("VALIDATED", "ERROR") and row.mode_count == 2
    assert reg.verify_integrity(fid) and reg.manuals(fid)
    assert len(reg.rows()) == 2  # the source fixture is untouched
    with pytest.raises(ValueError, match="PDF-IMPORT-002"):
        create_fixture_from_pdf(reg, mid, "", "x", [(c.name, c.channels) for c in cands])


def test_mode_names_come_from_the_heading_above_each_table(tmp_path):
    p = tmp_path / "t.pdf"; make_table_pdf(p)
    assert [c.name for c in px.extract(p)] == ["DMX Mode 1 - 3 channels", "DMX Mode 2 - 4 channels"]


def test_range_with_split_leading_zeros_and_long_names():
    from blumaforge.services import pdf_extract as px
    assert px.parse_range("00 5 -255") == (5, 255) and px.parse_range("000-255") == (0, 255)
    c = px._finish(px.ChannelDraft([1], "COB effect, see Appendix 1 for details, starting from 5, one effect for every 7 values"))
    assert c.name == "COB effect" and any(n.startswith("PDF-LONGTEXT") for n in c.notes)


def test_menu_like_candidate_is_low_confidence():
    from blumaforge.services.pdf_extract import Candidate, ChannelDraft
    names = ["A001", "CH", "U255", "C255", "R255", "G255", "B255", "F000", "CL01"]
    menu = Candidate("13CH settings", [ChannelDraft([i + 1], n) for i, n in enumerate(names)])
    assert menu.menu_like and menu.confidence == "LOW"
    real = Candidate("13CH", [ChannelDraft([i + 1], n) for i, n in enumerate(["Dimmer", "Strobe", "Red", "Green"])])
    assert not real.menu_like


def test_homoglyphs_and_multimode_header_table():
    from blumaforge.services.pdf_extract import clean, rows_to_channels
    assert clean("11 СН") == "11 CH" and clean("Ве an option") == "Be an option"
    assert clean("Канал 5") == "Канал 5"
    rows = [["CH", None, "Function", "Channel value", "Result"],
            ["11 CH", "6 СН", "", "", ""],
            ["", "", "Dimming", "000-255", "From dark to bright"],
            ["2", "", "Strobe", "000-003", "Off"], [None, None, None, "004-103", "Slow to fast"],
            ["3", "", "Red", "000-255", "dark to bright"]]
    chs = rows_to_channels(rows)
    assert [(c.offsets[0], c.name) for c in chs] == [(1, "Dimming"), (2, "Strobe"), (3, "Red")]
    assert len(chs[1].ranges) == 2 and any("PDF-MULTIMODE" in n for n in chs[0].notes)


def test_prose_numbered_lines_are_not_channels():
    from blumaforge.services.pdf_extract import lines_to_channels
    lines = ["2. PRODUCT INTRODUCTION", '3. Press”Certain”Key', "4. In the main interface press the up key now please",
             "1 Dimming", "0-255 Dim", "2 Strobe", "0-255 Slow"]
    assert [c.name for c in lines_to_channels(lines)] == ["Dimming", "Strobe"]


def test_headerless_table_keeps_first_channel_row():
    ch = px.rows_to_channels([["CH 4", "000-255", "Speed", "x"], ["CH 5", "000-255", "Color", "y"]])
    assert [(c.offsets[0], c.name) for c in ch] == [(4, "Speed"), (5, "Color")]


def test_repeated_channel_number_adds_ranges_not_channels():
    rows = [["CH", "Value", "Function"], ["9", "000-009", "Pattern 1"], ["9", "010-019", "Pattern 2"], ["10", "000-255", "Speed"]]
    ch = px.rows_to_channels(rows)
    assert [c.offsets[0] for c in ch] == [9, 10] and len(ch[0].ranges) == 2


def test_cross_mode_matrix():
    rows = [["CH №", "2CH mode", "6CH mode"], ["CH1", "0-255 total dimming", "0-255 red"], ["CH2", "0-255 strobe", "0-255 green"]]
    ch = px.matrix_to_channels(rows, 1)
    cands = px.split_candidates(ch)
    assert [(k.name, len(k.channels)) for k in cands] == [("2CH mode", 2), ("6CH mode", 2)]


def test_one_missing_channel_in_long_list_is_not_low():
    names = ["Pan", "Pan fine", "Tilt", "Tilt fine", "Speed", "Dimmer", "Strobe", "Color", "Prism", "Focus", "Auto", "Reset"]
    nums = [1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13]   # channel 9 missing in the manual table
    k = px.Candidate("m", [px.ChannelDraft([n], nm) for n, nm in zip(nums, names)])
    assert k.confidence in ("MEDIUM", "HIGH")


def test_numbering_jump_truncates_value_table_rows():
    chs = [px.ChannelDraft([i], f"Ch{i}") for i in range(1, 6)] + [px.ChannelDraft([130], "4000Hz"), px.ChannelDraft([131], "5000Hz")]
    k = px.split_candidates(chs)[0]
    assert len(k.channels) == 5 and any("PDF-TRUNCATED-JUMP" in w for w in k.warnings)


def test_headerless_continuation_table_extends_previous_channel():
    prev = px.ChannelDraft([11], "LED COLOR")
    ch = px.rows_to_channels([["11", "038-044", "LEE 345"], [None, "045-051", "LEE 194"], ["12", "000-255", "RING RED"]], prev=prev)
    assert [c.offsets[0] for c in ch] == [12] and len(prev.ranges) == 2


def test_bracket_channel_lines_with_inline_range():
    lines = ["[ CH1 ] Pan 0-255 0-540(degree)", "[ CH2 ] Pan Fine 0-255 0-2(degree)", "[ CH3 ] Dimmer 0-255 0-100% dimmer",
             "[ CH4 ] Strobe 0-3 Dark", "4-99 Pulse strobe", "[ CH5 ] 0-9 White", "10-19 Color1"]
    ch = px.lines_to_channels(lines)
    assert [c.offsets[0] for c in ch] == [1, 2, 3, 4, 5] and ch[0].name == "Pan" and len(ch[3].ranges) == 2 and ch[4].name == ""


def test_mode_name_limits_channel_count():
    chs = [px.ChannelDraft([i], f"Ch{i}", page=1) for i in range(1, 8)] + [px.ChannelDraft([9], "Extra", page=1), px.ChannelDraft([49], "Control", page=1)]
    k = px.split_candidates(chs, {1: "7 Channel mode"})[0]
    assert max(max(c.offsets) for c in k.channels) == 7
