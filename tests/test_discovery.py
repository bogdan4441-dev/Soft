import json
import shutil

import pytest

from blumaforge.core import fingerprint as fp
from blumaforge.services import discovery as dc
from blumaforge.services.registry import FixtureRegistry


@pytest.fixture
def env(db, corpus, tmp_path):
    reg = FixtureRegistry(db)
    lib = tmp_path / "lib"; lib.mkdir()
    return reg, dc.Discovery(reg, lib), lib, corpus


def test_fingerprint_is_derived_and_complete(env):
    reg, _d, _l, corpus = env
    fid = reg.import_gdtf(corpus["mover_rdm"])
    f = fp.describe(reg.document(fid))
    assert f["model"] == "SynthMover" and f["rdmManufacturerId"] is not None and f["firmware"]
    m = f["modes"][0]
    assert m["channels"] == 2 and m["fine"] == [True, True] and m["attributes"] == ["Pan", "Tilt"]
    assert f["pixels"] == 0


def test_same_file_ranks_first_and_unrelated_is_filtered(env):
    reg, d, lib, corpus = env
    a = reg.import_gdtf(corpus["mover_rdm"])
    reg.import_gdtf(corpus["dimmer"])
    shutil.copy(corpus["mover_rdm"], lib / "copy.gdtf")
    res = d.search(a, "SMART", 0.6)
    assert res and res[0].source == "library" and res[0].overall > 0.95
    assert all(c.trust == "UNKNOWN" for c in res)           # nothing local is ever "verified"
    assert not any("Dimmer" in c.label and c.overall >= .95 for c in res)
    assert reg.db.conn.execute("SELECT discovery_status FROM fixtures WHERE id=?", (a,)).fetchone()[0] == "FOUND"


def test_channels_mode_finds_oem_without_identity(env, tmp_path):
    reg, d, lib, corpus = env
    from blumaforge.adapters.gdtf import import_gdtf
    a = reg.import_gdtf(corpus["mover_rdm"])
    ir = import_gdtf(corpus["mover_rdm"])
    ir["metadata"]["manufacturer"], ir["metadata"]["model"] = "Other Brand", "Totally Different"
    ir["protocols"] = {}
    (lib / "oem.fixtureir.json").write_text(json.dumps(ir), encoding="utf-8")
    smart = {c.label: c for c in d.search(a, "SMART", 0.0)}
    ident = d.search(a, "IDENTITY", 0.6)
    chan = d.search(a, "CHANNELS", 0.9)
    assert any("oem" in c.label for c in chan)               # structure matches
    assert not any("oem" in c.label for c in ident)          # identity does not
    assert any("oem" in k for k in smart)


def test_broken_library_files_are_reported_not_fatal(env):
    reg, d, lib, corpus = env
    a = reg.import_gdtf(corpus["rgb"])
    (lib / "bad.gdtf").write_bytes(b"not a zip")
    (lib / "bad.json").write_text("{}", encoding="utf-8")
    (lib / "readme.txt").write_text("x")
    d.search(a, "SMART", 0.0)
    assert {n for n, _ in d.skipped} == {"bad.gdtf", "bad.json"}


def test_actions_never_overwrite_and_are_audited(env):
    reg, d, lib, corpus = env
    a = reg.import_gdtf(corpus["mover_rdm"])
    before, rev = reg.document(a), reg.revision(a)
    shutil.copy(corpus["mover_rdm"], lib / "copy.gdtf")
    cand = d.search(a, "SMART", 0.5)[0]
    d.use_as_evidence(cand.id)
    assert d.candidates(a)[0]["status"] == "EVIDENCE"
    new = d.import_to_sandbox(cand.id)
    assert new != a and reg.document(a) == before and reg.revision(a) == rev
    state = reg.db.conn.execute("SELECT state FROM fixtures WHERE id=?", (new,)).fetchone()[0]
    assert state == "DRAFT"
    cand2 = [c for c in d.candidates(a)][0]
    d.reject(cand2["id"])
    assert d.candidates(a)[0]["status"] == "REJECTED"
    actions = {r[0] for r in reg.db.conn.execute("SELECT action FROM audit_events")}
    assert {"discovery.search", "discovery.evidence", "discovery.import", "discovery.reject"} <= actions


def test_registry_candidate_cannot_be_imported(env):
    reg, d, lib, corpus = env
    a = reg.import_gdtf(corpus["mover_rdm"]); reg.import_gdtf(corpus["multi_mode"])
    res = d.search(a, "SMART", 0.0)
    reg_c = next(c for c in res if c.source == "registry")
    with pytest.raises(ValueError):
        d.import_to_sandbox(reg_c.id)


def test_new_search_replaces_old_unreviewed_candidates_only(env):
    reg, d, lib, corpus = env
    a = reg.import_gdtf(corpus["mover_rdm"]); reg.import_gdtf(corpus["multi_mode"])
    first = d.search(a, "SMART", 0.0)
    d.reject(first[0].id)
    again = d.search(a, "SMART", 0.0)
    rows = d.candidates(a)
    assert sum(1 for r in rows if r["status"] == "REJECTED") == 1 and len(rows) == len(again) + 1


def test_unknown_mode_and_scores_in_range(env):
    reg, d, lib, corpus = env
    a = reg.import_gdtf(corpus["rgb"]); reg.import_gdtf(corpus["dimmer"])
    with pytest.raises(ValueError):
        d.search(a, "MAGIC")
    for c in d.search(a, "SMART", 0.0):
        assert 0 <= c.overall <= 1 and all(v is None or 0 <= v <= 1 for v in c.scores.values())
