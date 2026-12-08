"""Regression tests on real files supplied by the user (GDTF export from GDTF Share, Avolites .d4)."""
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


def test_real_gdtf_with_mode_dependent_functions_imports_and_roundtrips(tmp_path):
    # real GDTF with several ChannelFunctions starting at the same DMX value used to yield dmxTo = -1 (schema failure)
    from blumaforge.adapters.gdtf.adapter import export_gdtf, import_gdtf
    ir = import_gdtf(DATA / "real_arc4418ip.gdtf")
    assert all(f["dmxTo"] >= f["dmxFrom"] for f in ir["runtimeModel"]["channelFunctions"])
    out = tmp_path / "x.gdtf"
    export_gdtf(ir, out)
    assert import_gdtf(out)["runtimeModel"]["channelFunctions"]


def test_avolites_d4_modes_channels_and_ranges():
    from blumaforge.services import avolites_d4, pdf_extract
    assert avolites_d4.identity(DATA / "real_b300.d4") == ("Free Color", "B300")
    cands = pdf_extract.extract(DATA / "real_b300.d4")
    assert [c.name for c in cands] == ["19 DMX", "16 DMX"]
    assert cands[0].footprint == 19 and cands[1].footprint == 16
    pan = cands[0].channels[0]
    assert pan.offsets == [1, 2] and pan.bits == 16
    shutter = next(c for c in cands[0].channels if c.name == "Shutter")
    assert (0, 0) in [(r.lo, r.hi) for r in shutter.ranges] and any(r.hi == 127 for r in shutter.ranges)


def test_d4_rejects_non_d4(tmp_path):
    from blumaforge.services import avolites_d4
    from blumaforge.services.pdf_extract import ExtractionError
    p = tmp_path / "a.d4"
    p.write_bytes(b"not xml at all")
    with pytest.raises(ExtractionError):
        avolites_d4.candidates(p)


def test_real_uplight_matrix_manual_gives_all_modes():
    from blumaforge.services import pdf_extract
    cands = {c.name: c for c in pdf_extract.extract(DATA / "real_uplight418.pdf")}
    assert {"2CH mode", "6CH mode", "8CH mode", "11CH mode"} <= set(cands)
    assert [len(cands[k].channels) for k in ("6CH mode", "8CH mode", "11CH mode")] == [6, 8, 11]
    assert cands["11CH mode"].channels[1].name.lower().startswith("red")


def test_real_arc4418ip_manual_11ch_mode():
    from blumaforge.services import pdf_extract
    best = max(pdf_extract.extract(DATA / "real_arc4418ip_manual.pdf"), key=lambda c: len(c.channels))
    assert len(best.channels) == 11 and best.channels[0].name == "Dimming" and best.confidence == "HIGH"


def test_real_arc4418ip_manual_both_modes():
    from blumaforge.services import pdf_extract
    c = {k.name: k for k in pdf_extract.extract(DATA / "real_arc4418ip_manual.pdf")}
    assert [x.name for x in c["6CH"].channels] == ["Red", "Green", "Blue", "White", "Amber", "Purple"]
    assert len(c["11CH"].channels) == 11


def test_real_warcraft_7ch_and_15ch_modes():
    from blumaforge.services import pdf_extract
    c = {k.name: k for k in pdf_extract.extract(DATA / "real_warcraft.pdf")}
    assert len(c["7CH"].channels) == 7 and len(c["15CH"].channels) == 15
    assert c["15CH"].channels[0].name == "Total dimming" and c["7CH"].channels[0].name.startswith("Main light")


def test_real_hotbeam350_22_channels_from_wrapped_table():
    from blumaforge.services import pdf_extract
    (k,) = pdf_extract.extract(DATA / "real_hotbeam350.pdf")
    offs = sorted(o for c in k.channels for o in c.offsets)
    assert offs == list(range(1, 23)) and k.confidence == "HIGH"
    by = {c.offsets[0]: c for c in k.channels}
    assert by[12].name == "CTO" and by[22].name == "Reset"
    assert len(by[13].ranges) == 21 and by[15].ranges[-1].hi == 255      # gobo rows continue across the page break
