import pytest

from blumaforge.services.firmware import FirmwareError, FirmwareRegistry


@pytest.fixture
def fw_ctx(tmp_path, corpus):
    from blumaforge.app import create_context
    ctx = create_context({"BLUMAFORGE_HOME": str(tmp_path / "home")})
    fid = ctx.registry.import_gdtf(corpus["mover_rdm"])
    yield ctx, fid
    ctx.db.close()


def test_add_list_update_remove(fw_ctx):
    ctx, fid = fw_ctx
    fw = ctx.firmware
    fw.add(fid, "1.0", modes=["Standard"], released="2020-01-01", evidence="manual v1")
    fw.add(fid, "2.0", modes=["Standard", "Extended"])
    assert [v["version"] for v in fw.versions(fid)] == ["1.0", "2.0"]
    with pytest.raises(FirmwareError) as e:
        fw.add(fid, "1.0"); assert e.value.code == "FW-002"
    with pytest.raises(FirmwareError):
        fw.add(fid, "  ")
    fw.update(fid, "1.0", notes="n", modes=["Standard", "Basic"])
    assert fw.get(fid, "1.0")["modes"] == ["Standard", "Basic"]
    fw.remove(fid, "2.0")
    with pytest.raises(FirmwareError):
        fw.get(fid, "2.0")


def test_unknown_modes_are_never_inherited(fw_ctx):
    ctx, fid = fw_ctx
    fw = ctx.firmware
    fw.add(fid, "1.0", modes=["Standard"])
    fw.add(fid, "2.0")  # modes not recorded
    assert fw.get(fid, "2.0")["modes_known"] is False
    assert fw.availability(fid, "standard") == {"1.0": True, "2.0": None}
    r = fw.compare(fid, "1.0", "2.0")
    assert r["status"] == "UNKNOWN" and r["unknown"] == ["2.0"] and not r["common"]


def test_compare_known(fw_ctx):
    ctx, fid = fw_ctx
    fw = ctx.firmware
    fw.add(fid, "1.0", modes=["Standard", "Basic"]); fw.add(fid, "2.0", modes=["standard", "Extended"])
    r = fw.compare(fid, "1.0", "2.0")
    assert r == {"status": "COMPARED", "unknown": [], "added": ["Extended"], "removed": ["Basic"], "common": ["Standard"]}


def test_audit_and_cascade(fw_ctx):
    ctx, fid = fw_ctx
    ctx.firmware.add(fid, "1.0", modes=[])
    acts = [r["action"] for r in ctx.db.conn.execute("SELECT action FROM audit_events")]
    assert "firmware.add" in acts
    ctx.registry.delete(fid)
    assert ctx.db.conn.execute("SELECT COUNT(*) FROM firmware_versions").fetchone()[0] == 0


def test_pdf_evidence_in_ir():
    from blumaforge.core import fixtureir as fir
    from blumaforge.services.pdf_extract import ChannelDraft
    from blumaforge.services.pdf_import import build_fixtureir
    ir = build_fixtureir("A", "B", [("M1", [ChannelDraft([1], "Dimmer", page=3, notes=["PDF-X: check"])])], source_name="x.pdf", source_sha256="0" * 64)
    assert fir.schema_errors(ir) == []
    ev = ir["provenance"]["evidence"][0]
    assert ev["page"] == 3 and ev["method"] == "heuristic-pdf" and ev["notes"] == ["PDF-X: check"]
