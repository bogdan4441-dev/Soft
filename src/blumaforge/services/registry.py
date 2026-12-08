"""Fixture Registry service: persistence + projections over FixtureIR documents."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from ..adapters.gdtf import import_gdtf
from ..core import fixtureir as fir
from ..storage.db import Database, dumps
from ..validation import engine
from . import audit

LIFECYCLE = ("DRAFT", "PARSED", "VALIDATED", "CROSS_VERIFIED", "PHYSICALLY_VERIFIED", "CERTIFIED", "ERROR")
EVIDENCE_ONLY = {"CROSS_VERIFIED", "PHYSICALLY_VERIFIED", "CERTIFIED"}  # never set automatically


@dataclass
class RegistryRow:
    id: str
    manufacturer: str
    name: str
    mode_count: int
    mode_names: list[str]
    footprints: list[int]
    firmware: str
    fixtureir_version: str
    validation: str
    source: str
    modified: str
    discovery: str
    state: str


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class FixtureRegistry:
    MAX_MANUAL_BYTES = 200 * 1024 * 1024

    def __init__(self, db: Database, backup_dir: Path | None = None, manuals_dir: Path | None = None):
        self.db = db
        self.backup_dir = Path(backup_dir) if backup_dir else None
        self.manuals_dir = Path(manuals_dir) if manuals_dir else None

    def import_gdtf(self, path: str | Path) -> str:
        path = Path(path)
        try:
            ir = import_gdtf(path)
        except Exception as exc:
            audit.record(self.db, "import.failed", source=path.name, error=str(exc))
            raise
        digest = sha256_file(path)  # original source is never modified (CONV-008)
        ir["provenance"] = {"sources": [{"format": "GDTF", "fileName": path.name, "sha256": digest, "importedAt": audit.now()}]}
        return self.add_document(ir, source_format="GDTF", source_name=path.name, source_sha256=digest)

    def add_document(self, ir: dict, *, source_format: str, source_name: str, source_sha256: str) -> str:
        errs = fir.schema_errors(ir)
        if errs:
            audit.record(self.db, "import.rejected", source=source_name, errors=errs[:5])
            raise ValueError("FixtureIR schema validation failed: " + "; ".join(errs[:3]))
        fid = "fx-" + uuid.uuid4().hex[:12]
        ts = audit.now()
        with self.db.transaction() as c:
            c.execute("INSERT INTO fixtures (id,state,source_format,source_name,source_sha256,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                      (fid, "PARSED", source_format, source_name, source_sha256, ts, ts))
            c.execute("INSERT INTO fixture_documents (fixture_id,revision,fixtureir_version,sha256,document,created_at) VALUES (?,?,?,?,?,?)", (fid, 1, ir["schemaVersion"], fir.document_hash(ir), dumps(ir), ts))
            audit.record(self.db, "fixture.import", fid, source=source_name, sha256=source_sha256)
        self.validate(fid)
        return fid

    def document(self, fid: str) -> dict:
        row = self.db.conn.execute("SELECT document FROM fixture_documents WHERE fixture_id=? ORDER BY revision DESC LIMIT 1", (fid,)).fetchone()
        if not row:
            raise KeyError(fid)
        return json.loads(row["document"])

    def latest_report(self, fid: str) -> dict | None:
        row = self.db.conn.execute("SELECT report FROM validation_reports WHERE fixture_id=? ORDER BY id DESC LIMIT 1", (fid,)).fetchone()
        return json.loads(row["report"]) if row else None

    def verify_integrity(self, fid: str) -> bool:
        """Stored document hash must match its content (integrity validation)."""
        row = self.db.conn.execute("SELECT sha256, document FROM fixture_documents WHERE fixture_id=? ORDER BY revision DESC LIMIT 1", (fid,)).fetchone()
        return bool(row) and fir.document_hash(json.loads(row["document"])) == row["sha256"]

    def rows(self, query: str = "") -> list[RegistryRow]:
        out = []
        q = query.strip().lower()
        for r in self.db.conn.execute("SELECT * FROM fixtures ORDER BY updated_at DESC, id"):
            ir = self.document(r["id"])
            md = ir["metadata"]
            if q and q not in f"{md.get('manufacturer','')} {md.get('model','')}".lower():
                continue
            rep = self.latest_report(r["id"])
            svs = ir.get("protocols", {}).get("rdm", {}).get("softwareVersions", [])
            out.append(RegistryRow(
                id=r["id"], manufacturer=md.get("manufacturer", ""), name=md.get("model", ""),
                mode_count=fir.mode_count(ir), mode_names=fir.mode_names(ir), footprints=fir.footprints(ir),
                firmware=", ".join(f"0x{s['value']:08X}" for s in svs if s.get("value") is not None) or "—",
                fixtureir_version=ir["schemaVersion"], validation=rep["status"] if rep else "NOT_RUN",
                source=r["source_name"] or "", modified=r["updated_at"], discovery=r["discovery_status"], state=r["state"]))
        return out

    def validate(self, fid: str) -> dict:
        ir = self.document(fid)
        report = engine.validate(ir)
        if not self.verify_integrity(fid):
            report["issues"].append({"code": "HASH-001", "severity": "ERROR", "params": {}, "mode": None, "channel": None,
                                     "message": "Stored document hash does not match its content."})
            report["summary"]["ERROR"] += 1
            report["status"] = "ERROR"
        rev = self.db.conn.execute("SELECT MAX(revision) m FROM fixture_documents WHERE fixture_id=?", (fid,)).fetchone()["m"]
        with self.db.transaction() as c:
            c.execute("INSERT INTO validation_reports (fixture_id,revision,status,report,created_at) VALUES (?,?,?,?,?)",
                      (fid, rev, report["status"], dumps(report), audit.now()))
            state = c.execute("SELECT state FROM fixtures WHERE id=?", (fid,)).fetchone()["state"]
            new_state = state
            if report["status"] == "ERROR":
                new_state = "ERROR"
            elif state in ("PARSED", "ERROR", "DRAFT"):
                new_state = "VALIDATED"
            if new_state != state:
                c.execute("UPDATE fixtures SET state=?, updated_at=? WHERE id=?", (new_state, audit.now(), fid))
            audit.record(self.db, "fixture.validate", fid, status=report["status"], summary=report["summary"])
        return report

    def set_state(self, fid: str, state: str, *, reason: str, actor: str = "user") -> None:
        if state not in LIFECYCLE:
            raise ValueError(f"Unknown lifecycle state: {state}")
        if state in EVIDENCE_ONLY:
            raise PermissionError(f"{state} requires independent evidence workflow (not available in 0.1.0 Alpha).")
        with self.db.transaction() as c:
            c.execute("UPDATE fixtures SET state=?, updated_at=? WHERE id=?", (state, audit.now(), fid))
            audit.record(self.db, "fixture.state", fid, actor=actor, state=state, reason=reason)

    def backup(self, fid: str) -> Path | None:
        """Write the FixtureIR document next to the DB backups (before destructive operations)."""
        if not self.backup_dir:
            return None
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = audit.now().replace(":", "").replace("-", "")
        p = self.backup_dir / f"{fid}-{stamp}.fixtureir.json"
        p.write_text(json.dumps(self.document(fid), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def delete(self, fid: str) -> Path | None:
        b = self.backup(fid)  # backup before destructive operation
        with self.db.transaction() as c:
            c.execute("DELETE FROM fixtures WHERE id=?", (fid,))
            audit.record(self.db, "fixture.delete", fid, backup=b.name if b else None)
        return b

    # ---------- editing: immutable revisions + autosave drafts ----------
    def revision(self, fid: str) -> int:
        row = self.db.conn.execute("SELECT MAX(revision) m FROM fixture_documents WHERE fixture_id=?", (fid,)).fetchone()
        return row["m"] or 0

    def document_at(self, fid: str, revision: int) -> dict:
        row = self.db.conn.execute("SELECT document FROM fixture_documents WHERE fixture_id=? AND revision=?", (fid, revision)).fetchone()
        if not row:
            raise KeyError((fid, revision))
        return json.loads(row["document"])

    def revisions(self, fid: str) -> list[dict]:
        return [dict(r) for r in self.db.conn.execute(
            "SELECT revision, sha256, created_at, note FROM fixture_documents WHERE fixture_id=? ORDER BY revision DESC", (fid,))]

    def save_revision(self, fid: str, ir: dict, *, note: str = "", changes: list[str] | None = None, actor: str = "user") -> int:
        """Store an edited document as a NEW revision (earlier revisions stay immutable) and re-validate.
        An edit invalidates earlier verification: lifecycle goes back to DRAFT until validation runs again."""
        errs = fir.schema_errors(ir)
        if errs:
            raise ValueError("FixtureIR schema validation failed: " + "; ".join(errs[:3]))
        if "modeCount" in ir:
            raise ValueError("modeCount is derived and must not be stored")
        rev = self.revision(fid) + 1
        ts = audit.now()
        with self.db.transaction() as c:
            c.execute("INSERT INTO fixture_documents (fixture_id,revision,fixtureir_version,sha256,document,created_at,note) VALUES (?,?,?,?,?,?,?)",
                      (fid, rev, ir["schemaVersion"], fir.document_hash(ir), dumps(ir), ts, note))
            c.execute("UPDATE fixtures SET state='DRAFT', updated_at=? WHERE id=?", (ts, fid))
            c.execute("DELETE FROM edit_drafts WHERE fixture_id=?", (fid,))
            audit.record(self.db, "fixture.edit", fid, actor=actor, revision=rev, note=note, changes=(changes or [])[:50])
        self.validate(fid)
        return rev

    def revert_to(self, fid: str, revision: int) -> int:
        """Reverting never rewrites history: the old document becomes a new revision."""
        return self.save_revision(fid, self.document_at(fid, revision), note=f"revert to r{revision}",
                                  changes=[f"revert to revision {revision}"])

    def save_draft(self, fid: str, ir: dict, base_revision: int) -> None:
        with self.db.transaction() as c:
            c.execute("INSERT INTO edit_drafts (fixture_id,base_revision,document,saved_at) VALUES (?,?,?,?) "
                      "ON CONFLICT(fixture_id) DO UPDATE SET base_revision=excluded.base_revision, document=excluded.document, saved_at=excluded.saved_at",
                      (fid, base_revision, dumps(ir), audit.now()))

    def draft(self, fid: str) -> dict | None:
        row = self.db.conn.execute("SELECT * FROM edit_drafts WHERE fixture_id=?", (fid,)).fetchone()
        if not row:
            return None
        return {"base_revision": row["base_revision"], "saved_at": row["saved_at"], "document": json.loads(row["document"])}

    def discard_draft(self, fid: str) -> None:
        with self.db.transaction() as c:
            c.execute("DELETE FROM edit_drafts WHERE fixture_id=?", (fid,))

    def drafts(self) -> list[str]:
        return [r["fixture_id"] for r in self.db.conn.execute("SELECT fixture_id FROM edit_drafts")]

    # ---------- manuals (PDF attachments; content is NOT parsed) ----------
    def add_manual(self, fid: str, path: str | Path) -> int:
        """Copy a PDF into the Manuals folder and link it to a fixture. The original file is only read."""
        path = Path(path)
        if self.manuals_dir is None:
            raise RuntimeError("Manuals folder is not configured")
        if not self.db.conn.execute("SELECT 1 FROM fixtures WHERE id=?", (fid,)).fetchone():
            raise KeyError(fid)
        size = path.stat().st_size
        if size > self.MAX_MANUAL_BYTES:
            raise ValueError("MANUAL-002: file is larger than 200 MB")
        with open(path, "rb") as f:
            if not f.read(1024).lstrip(b"\xef\xbb\xbf\r\n ").startswith(b"%PDF-"):
                raise ValueError("MANUAL-001: not a PDF file (missing %PDF- header)")
        digest = sha256_file(path)
        if self.db.conn.execute("SELECT 1 FROM fixture_manuals WHERE fixture_id=? AND sha256=?", (fid, digest)).fetchone():
            raise ValueError("MANUAL-003: this PDF is already attached to the fixture")
        self.manuals_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w.\- ]", "_", path.stem)[:80] or "manual"
        dest = self.manuals_dir / f"{fid}-{digest[:8]}-{safe}.pdf"
        shutil.copyfile(path, dest)
        with self.db.transaction() as c:
            cur = c.execute("INSERT INTO fixture_manuals (fixture_id,file_name,stored_path,sha256,size,added_at) VALUES (?,?,?,?,?,?)",
                            (fid, path.name, str(dest), digest, size, audit.now()))
            audit.record(self.db, "manual.add", fid, file=path.name, sha256=digest)
        return cur.lastrowid

    def manuals(self, fid: str | None = None) -> list[dict]:
        q = "SELECT m.*, f.id AS fid FROM fixture_manuals m JOIN fixtures f ON f.id=m.fixture_id"
        args: tuple = ()
        if fid:
            q += " WHERE m.fixture_id=?"; args = (fid,)
        return [dict(r) for r in self.db.conn.execute(q + " ORDER BY m.added_at DESC, m.id DESC", args)]

    def remove_manual(self, manual_id: int) -> None:
        row = self.db.conn.execute("SELECT * FROM fixture_manuals WHERE id=?", (manual_id,)).fetchone()
        if not row:
            raise KeyError(manual_id)
        with self.db.transaction() as c:
            c.execute("DELETE FROM fixture_manuals WHERE id=?", (manual_id,))
            audit.record(self.db, "manual.remove", row["fixture_id"], file=row["file_name"])
        Path(row["stored_path"]).unlink(missing_ok=True)  # our own stored copy only; the user's original is untouched
