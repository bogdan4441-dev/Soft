import pytest

from blumaforge.adapters.gdtf import import_gdtf
from blumaforge.core import diff, fixtureir as fir
from blumaforge.validation.engine import validate


def codes(report):
    return {i["code"] for i in report["issues"]}


def test_clean_fixtures_pass_without_errors(corpus):
    for key in ("dimmer", "rgb", "mover_rdm", "multi_mode"):
        rep = validate(import_gdtf(corpus[key]))
        assert rep["summary"]["ERROR"] == 0, (key, rep["issues"])


def test_mode_count_is_derived_not_stored(corpus):
    ir = import_gdtf(corpus["multi_mode"])
    assert "modeCount" not in ir
    assert fir.mode_count(ir) == 2 and fir.mode_names(ir) == ["Basic", "Extended"]
    assert fir.footprints(ir) == [1, 2]
    ir["modeCount"] = 5
    assert fir.schema_errors(ir)  # stored modeCount is rejected


def test_overlap_is_error_with_navigation_info(corpus):
    rep = validate(import_gdtf(corpus["broken_overlap"]))
    assert rep["status"] == "ERROR"
    issue = next(i for i in rep["issues"] if i["code"] == "DMX-001")
    assert issue["mode"] == "Bad" and issue["channel"] == 2


def test_16bit_resolution_and_rdm(corpus):
    ir = import_gdtf(corpus["mover_rdm"])
    assert ir["variants"][0]["modes"][0]["channels"][0]["resolution"] == "BIT_16"
    assert ir["protocols"]["rdm"]["manufacturerId"] == 0x7FF0
    assert validate(ir)["summary"]["ERROR"] == 0


def test_rdm_unknown_mode_and_range(corpus):
    ir = import_gdtf(corpus["mover_rdm"])
    ir["protocols"]["rdm"]["softwareVersions"][0]["personalities"][0]["dmxModeRef"] = "Nope"
    ir["protocols"]["rdm"]["deviceModelId"] = 70000
    c = codes(validate(ir))
    assert {"RDM-001", "RDM-002"} <= c


def test_validate_does_not_mutate(corpus):
    ir = import_gdtf(corpus["rgb"])
    before = fir.canonical_json(ir)
    validate(ir)
    assert fir.canonical_json(ir) == before


def test_diff_identical_and_changed(corpus):
    a = import_gdtf(corpus["mover_rdm"])
    assert diff.compare(a, a)["differences"] == []
    b = import_gdtf(corpus["mover_rdm"])
    b["variants"][0]["modes"][0]["channels"][0]["offset"] = [5, 6]
    res = diff.compare(a, b)
    assert res["differences"] and res["semanticFidelity"] < 1


def test_ukrainian_messages_cover_all_codes():
    import json
    from blumaforge.paths import resource_root
    from blumaforge.validation.engine import MESSAGES
    uk = json.loads((resource_root() / "resources/i18n/validation.uk.json").read_text(encoding="utf-8"))
    missing = [c for c in MESSAGES if c not in uk]
    assert not missing, missing
