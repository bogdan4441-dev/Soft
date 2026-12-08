import json

import pytest

from blumaforge.adapters import registry as adapters
from blumaforge.adapters.gdtf import import_gdtf
from blumaforge.services.conversion import UnsupportedFormat, convert, convert_document


def test_gdtf_to_gdtf_roundtrip_session(corpus, tmp_path):
    out = tmp_path / "out.gdtf"
    s = convert(corpus["mover_rdm"], "GDTF", "GDTF", out)
    assert out.exists() and s["roundtrip"]["status"] in ("PASS", "WARNING")
    assert s["source"]["digest"]["algorithm"] == "SHA256"
    assert any(i["code"] == "CONV-DEFAULTS-001" and i["severity"] == "INFO" for i in s["issues"])


def test_gdtf_to_fixtureir_json(corpus, tmp_path):
    out = tmp_path / "x.fixtureir.json"
    s = convert(corpus["rgb"], "GDTF", "FIXTUREIR", out)
    assert s["roundtrip"]["status"] == "PASS" and json.loads(out.read_text(encoding="utf-8"))["schemaVersion"] == "3.2-G"


def test_invalid_source_is_blocked_and_nothing_written(corpus, tmp_path):
    out = tmp_path / "o.gdtf"
    s = convert(corpus["broken_overlap"], "GDTF", "GDTF", out)
    assert s["status"] == "SOURCE_INVALID" and not out.exists()


def test_output_cannot_overwrite_source(corpus):
    with pytest.raises(ValueError):
        convert(corpus["rgb"], "GDTF", "GDTF", corpus["rgb"])


@pytest.mark.parametrize("fmt", ["GRANDMA3_XML", "AVOLITES_D4", "CHAMSYS_HED", "HOG_LIBRARY_ARCHIVE", "EOS_PROFILE", "ONYX_FIXTURE_LIBRARY"])
def test_planned_and_research_formats_are_refused(corpus, tmp_path, fmt):
    ir = import_gdtf(corpus["rgb"])
    with pytest.raises(UnsupportedFormat) as e:
        convert_document(ir, "GDTF", fmt, tmp_path / "x.bin")
    assert e.value.code == "CONV-UNSUPPORTED-001"


def test_lossy_is_never_pass(corpus, tmp_path):
    ir = import_gdtf(corpus["rgb"])
    ir["conversion"]["warnings"].append({"code": "GDTF-IMPORT-PARTIAL", "path": "Relations", "message": "not mapped"})
    s = convert_document(ir, "GDTF", "GDTF", tmp_path / "o.gdtf")
    assert s["status"] == "COMPLETED_WITH_WARNINGS" and s["status"] != "ROUNDTRIP_VERIFIED"


def test_adapter_registry_is_honest():
    a = adapters.load()
    assert a["FIXTUREIR"].import_status == "VERIFIED"
    assert a["GDTF"].import_status == "EXPERIMENTAL"  # never VERIFIED without Windows/evidence
    for k in ("GRANDMA3_XML", "AVOLITES_D4", "CHAMSYS_HED"):
        assert a[k].export_status == "PLANNED" and not a[k].can("export")
    for k in ("HOG_LIBRARY_ARCHIVE", "EOS_PROFILE", "ONYX_FIXTURE_LIBRARY"):
        assert a[k].import_status == "RESEARCH_REQUIRED"
