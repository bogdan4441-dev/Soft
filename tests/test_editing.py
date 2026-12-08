import copy

import pytest

from blumaforge.core import fixtureir as fir
from blumaforge.services import editing as ed
from blumaforge.services.registry import FixtureRegistry
from blumaforge.validation import engine


@pytest.fixture
def reg(db, corpus):
    r = FixtureRegistry(db)
    return r, r.import_gdtf(corpus["mover_rdm"])


def first_mode(ir):
    return next(iter(fir.iter_modes(ir)))["name"]


def test_operations_never_mutate_input(reg):
    r, fid = reg
    ir = r.document(fid)
    snap = copy.deepcopy(ir)
    m = first_mode(ir)
    ed.rename_mode(ir, m, "Renamed")
    ed.set_channel_offsets(ir, m, 1, [1, 2])
    ed.add_channel(ir, m, [200])
    ed.delete_channel(ir, m, 1)
    assert ir == snap


def test_rename_mode_keeps_rdm_link(reg):
    r, fid = reg
    ir = r.document(fid)
    m = first_mode(ir)
    new = ed.rename_mode(ir, m, "Extended")
    assert "RDM-001" not in {i["code"] for i in engine.validate(new)["issues"]}
    with pytest.raises(ed.EditError):
        ed.rename_mode(new, "Extended", "")


def test_offsets_drive_resolution_and_footprint(reg):
    r, fid = reg
    ir = r.document(fid)
    m = first_mode(ir)
    new = ed.set_channel_offsets(ir, m, 1, [1, 2])
    ch = next(iter(fir.iter_modes(new)))["channels"][0]
    assert ch["resolution"] == "BIT_16" and ch["offset"] == [1, 2]
    for bad in ([], [0], [513], [1, 1], [1, 2, 3, 4, 5], ["x"]):
        with pytest.raises(ed.EditError):
            ed.set_channel_offsets(ir, m, 1, bad)


def test_add_and_delete_channel_stay_schema_valid(reg):
    r, fid = reg
    ir = r.document(fid)
    m = first_mode(ir)
    n0 = len(next(iter(fir.iter_modes(ir)))["channels"])
    top = next(iter(fir.iter_modes(ir)))["footprint"]
    new = ed.add_channel(ir, m, [top + 1], "Shutter", "Strobe")
    assert fir.schema_errors(new) == []
    assert len(next(iter(fir.iter_modes(new)))["channels"]) == n0 + 1
    assert next(iter(fir.iter_modes(new)))["footprint"] == top + 1
    back = ed.delete_channel(new, m, n0 + 1)
    assert fir.schema_errors(back) == []
    assert len(back["runtimeModel"]["channelFunctions"]) == len(ir["runtimeModel"]["channelFunctions"])
    assert len(back["runtimeModel"]["controlOperations"]) == len(ir["runtimeModel"]["controlOperations"])


def test_attribute_and_range_edits(reg):
    r, fid = reg
    ir = r.document(fid)
    m = first_mode(ir)
    new = ed.set_channel_attribute(ir, m, 1, "MyAttr")
    idx = fir.index(new)
    lc = idx["logical"][next(iter(fir.iter_modes(new)))["channels"][0]["logicalChannelIds"][0]]
    assert lc["attributeRef"] == "MyAttr"
    with pytest.raises(ed.EditError):
        ed.set_channel_attribute(ir, m, 1, "bad name!")
    ch = next(iter(fir.iter_modes(ir)))["channels"][0]
    fn = fir.channel_functions(ir, ch)[0][1]
    with pytest.raises(ed.EditError):
        ed.set_function_range(ir, m, 1, fn["id"], 10, 70000)
    ok = ed.set_function_range(ir, m, 1, fn["id"], 0, 100)
    assert [c for c in ed.changes(ir, ok) if c.startswith("range")]


def test_save_revision_keeps_history_and_resets_state(reg):
    r, fid = reg
    ir = r.document(fid)
    m = first_mode(ir)
    new = ed.rename_mode(ir, m, "Renamed")
    rev = r.save_revision(fid, new, note="rename", changes=ed.changes(ir, new))
    assert rev == 2 and r.revision(fid) == 2
    assert fir.mode_names(r.document(fid)) == ["Renamed"] + fir.mode_names(ir)[1:]
    assert r.document_at(fid, 1) == ir  # earlier revision immutable
    assert r.verify_integrity(fid)
    back = r.revert_to(fid, 1)
    assert back == 3 and r.document(fid) == ir
    assert [x["revision"] for x in r.revisions(fid)] == [3, 2, 1]
    ev = r.db.conn.execute("SELECT detail FROM audit_events WHERE action='fixture.edit'").fetchall()
    assert len(ev) == 2


def test_edit_resets_verified_state_to_validation(reg):
    r, fid = reg
    ir = r.document(fid)
    r.save_revision(fid, ed.rename_mode(ir, first_mode(ir), "X"))
    state = r.db.conn.execute("SELECT state FROM fixtures WHERE id=?", (fid,)).fetchone()["state"]
    assert state in ("VALIDATED", "ERROR")  # never keeps an old stronger state


def test_save_rejects_stored_modecount_and_bad_schema(reg):
    r, fid = reg
    ir = r.document(fid)
    bad = dict(ir, modeCount=3)
    with pytest.raises(ValueError):
        r.save_revision(fid, bad)
    with pytest.raises(ValueError):
        r.save_revision(fid, {"schemaVersion": "3.2-G"})


def test_autosave_draft_roundtrip(reg):
    r, fid = reg
    ir = r.document(fid)
    assert r.draft(fid) is None
    new = ed.rename_mode(ir, first_mode(ir), "Draft")
    r.save_draft(fid, new, r.revision(fid))
    r.save_draft(fid, new, r.revision(fid))  # upsert
    d = r.draft(fid)
    assert d["document"] == new and d["base_revision"] == 1 and r.drafts() == [fid]
    r.discard_draft(fid)
    assert r.draft(fid) is None
    assert r.document(fid) == ir  # drafts never touch the stored revision


def test_save_clears_draft(reg):
    r, fid = reg
    ir = r.document(fid)
    new = ed.rename_mode(ir, first_mode(ir), "Z")
    r.save_draft(fid, new, 1)
    r.save_revision(fid, new)
    assert r.draft(fid) is None
