import json
import sqlite3

import pytest

from blumaforge.services import audit
from blumaforge.services.registry import FixtureRegistry
from blumaforge.storage.db import Database, LATEST


def test_migration_sets_user_version_and_is_idempotent(tmp_path):
    p = tmp_path / "x.db"
    Database(p).close()
    d = Database(p)
    assert d.version() == LATEST and d.integrity_ok()
    d.close()


def test_newer_schema_is_refused(tmp_path):
    p = tmp_path / "x.db"
    c = sqlite3.connect(p)
    c.execute(f"PRAGMA user_version = {LATEST + 5}")
    c.close()
    with pytest.raises(RuntimeError):
        Database(p)


def test_import_stores_document_hash_and_audit(db, corpus):
    reg = FixtureRegistry(db)
    fid = reg.import_gdtf(corpus["mover_rdm"])
    rows = reg.rows()
    assert len(rows) == 1 and rows[0].mode_count == 1 and rows[0].footprints == [4]
    assert rows[0].state == "VALIDATED" and rows[0].validation in ("PASS", "WARNING")
    assert reg.verify_integrity(fid)
    actions = [r["action"] for r in db.conn.execute("SELECT action FROM audit_events")]
    assert "fixture.import" in actions and "fixture.validate" in actions


def test_invalid_fixture_goes_to_error_state(db, corpus):
    reg = FixtureRegistry(db)
    fid = reg.import_gdtf(corpus["broken_overlap"])
    assert reg.rows()[0].state == "ERROR" and reg.latest_report(fid)["status"] == "ERROR"


def test_original_source_is_unchanged(db, corpus):
    before = corpus["rgb"].read_bytes()
    FixtureRegistry(db).import_gdtf(corpus["rgb"])
    assert corpus["rgb"].read_bytes() == before


@pytest.mark.parametrize("state", ["CROSS_VERIFIED", "PHYSICALLY_VERIFIED", "CERTIFIED"])
def test_evidence_states_cannot_be_set_by_app(db, corpus, state):
    reg = FixtureRegistry(db)
    fid = reg.import_gdtf(corpus["rgb"])
    with pytest.raises(PermissionError):
        reg.set_state(fid, state, reason="try")


def test_unknown_state_rejected(db, corpus):
    reg = FixtureRegistry(db)
    with pytest.raises(ValueError):
        reg.set_state(reg.import_gdtf(corpus["rgb"]), "BOGUS", reason="x")


def test_tampered_document_detected(db, corpus):
    reg = FixtureRegistry(db)
    fid = reg.import_gdtf(corpus["rgb"])
    doc = reg.document(fid)
    doc["metadata"]["model"] = "Tampered"
    db.conn.execute("UPDATE fixture_documents SET document=? WHERE fixture_id=?", (json.dumps(doc), fid))
    assert not reg.verify_integrity(fid)
    assert reg.validate(fid)["status"] == "ERROR"


def test_search_and_delete_with_backup(db, corpus, tmp_path):
    reg = FixtureRegistry(db, backup_dir=tmp_path / "bk")
    a = reg.import_gdtf(corpus["rgb"])
    reg.import_gdtf(corpus["dimmer"])
    assert [r.name for r in reg.rows("rgb")] == ["SynthRGB"]
    backup = reg.delete(a)
    assert backup.exists() and len(reg.rows()) == 1


def test_transaction_rolls_back_on_error(db):
    with pytest.raises(RuntimeError):
        with db.transaction() as c:
            audit.record(db, "x")
            raise RuntimeError("boom")
    assert db.conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0


# ---------- manuals ----------
def _pdf(path, body=b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"):
    path.write_bytes(body)
    return path


def test_add_manual_copies_and_hashes(db, corpus, tmp_path):
    reg = FixtureRegistry(db, manuals_dir=tmp_path / "Manuals")
    fid = reg.import_gdtf(corpus["rgb"])
    src = _pdf(tmp_path / "Мануал (v1).pdf")
    before = src.read_bytes()
    mid = reg.add_manual(fid, src)
    m = reg.manuals(fid)[0]
    assert m["id"] == mid and m["size"] == len(before) and len(m["sha256"]) == 64
    assert (tmp_path / "Manuals").glob("*.pdf") and __import__("pathlib").Path(m["stored_path"]).read_bytes() == before
    assert src.read_bytes() == before  # original untouched


def test_manual_rejects_non_pdf_and_duplicates(db, corpus, tmp_path):
    reg = FixtureRegistry(db, manuals_dir=tmp_path / "M")
    fid = reg.import_gdtf(corpus["rgb"])
    fake = tmp_path / "fake.pdf"; fake.write_bytes(b"MZ not a pdf")
    with pytest.raises(ValueError, match="MANUAL-001"):
        reg.add_manual(fid, fake)
    ok = _pdf(tmp_path / "a.pdf")
    reg.add_manual(fid, ok)
    with pytest.raises(ValueError, match="MANUAL-003"):
        reg.add_manual(fid, ok)
    assert len(reg.manuals(fid)) == 1


def test_manual_unknown_fixture_and_remove(db, corpus, tmp_path):
    reg = FixtureRegistry(db, manuals_dir=tmp_path / "M")
    with pytest.raises(KeyError):
        reg.add_manual("fx-nope", _pdf(tmp_path / "a.pdf"))
    fid = reg.import_gdtf(corpus["rgb"])
    mid = reg.add_manual(fid, _pdf(tmp_path / "b.pdf"))
    stored = __import__("pathlib").Path(reg.manuals(fid)[0]["stored_path"])
    reg.remove_manual(mid)
    assert not stored.exists() and reg.manuals(fid) == []
    assert (tmp_path / "b.pdf").exists()


def test_deleting_fixture_removes_manual_rows(db, corpus, tmp_path):
    reg = FixtureRegistry(db, manuals_dir=tmp_path / "M")
    fid = reg.import_gdtf(corpus["rgb"])
    reg.add_manual(fid, _pdf(tmp_path / "c.pdf"))
    reg.delete(fid)
    assert reg.manuals() == []
