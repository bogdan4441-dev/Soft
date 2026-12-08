"""Firmware Registry (spec §14): firmware versions per fixture with explicit mode availability.

Rule: mode availability is NEVER carried from one firmware to another. A version whose modes were not
recorded is UNKNOWN, not "same as the previous one"."""
from __future__ import annotations

import json

from . import audit


class FirmwareError(ValueError):
    def __init__(self, code: str, msg: str):
        super().__init__(f"{code}: {msg}")
        self.code = code


def _norm(modes: list[str]) -> list[str]:
    seen: list[str] = []
    for m in modes:
        m = " ".join(str(m).split())
        if m and m.lower() not in (x.lower() for x in seen):
            seen.append(m)
    return seen


class FirmwareRegistry:
    def __init__(self, db):
        self.db = db

    def _row(self, r) -> dict:
        d = dict(r)
        d["modes"] = json.loads(d["modes"])
        d["modes_known"] = bool(d["modes_known"])
        return d

    def versions(self, fid: str) -> list[dict]:
        return [self._row(r) for r in self.db.conn.execute(
            "SELECT * FROM firmware_versions WHERE fixture_id=? ORDER BY id", (fid,))]

    def get(self, fid: str, version: str) -> dict:
        r = self.db.conn.execute("SELECT * FROM firmware_versions WHERE fixture_id=? AND version=?", (fid, version)).fetchone()
        if not r:
            raise FirmwareError("FW-003", f"firmware {version!r} not found")
        return self._row(r)

    def add(self, fid: str, version: str, *, modes: list[str] | None = None, released: str = "", notes: str = "",
            evidence: str = "") -> int:
        """`modes=None` means the mode list is not known for this firmware (UNKNOWN); `[]` means known to have none."""
        version = version.strip()
        if not version:
            raise FirmwareError("FW-001", "firmware version is required")
        if self.db.conn.execute("SELECT 1 FROM firmware_versions WHERE fixture_id=? AND version=?", (fid, version)).fetchone():
            raise FirmwareError("FW-002", f"firmware {version!r} already exists for this fixture")
        known = modes is not None
        with self.db.transaction() as c:
            cur = c.execute("INSERT INTO firmware_versions (fixture_id,version,released,notes,modes,modes_known,evidence,created_at) VALUES (?,?,?,?,?,?,?,?)",
                            (fid, version, released.strip(), notes.strip(), json.dumps(_norm(modes or []), ensure_ascii=False),
                             int(known), evidence.strip(), audit.now()))
            audit.record(self.db, "firmware.add", fid, version=version, modes_known=known)
        return cur.lastrowid

    def update(self, fid: str, version: str, *, modes: list[str] | None = ..., released: str | None = None,
               notes: str | None = None, evidence: str | None = None) -> None:
        cur = self.get(fid, version)
        sets, vals = [], []
        if modes is not ...:
            sets += ["modes=?", "modes_known=?"]
            vals += [json.dumps(_norm(modes or []), ensure_ascii=False), int(modes is not None)]
        for col, val in (("released", released), ("notes", notes), ("evidence", evidence)):
            if val is not None:
                sets.append(f"{col}=?"); vals.append(val.strip())
        if not sets:
            return
        with self.db.transaction() as c:
            c.execute(f"UPDATE firmware_versions SET {', '.join(sets)} WHERE fixture_id=? AND version=?", (*vals, fid, version))
            audit.record(self.db, "firmware.update", fid, version=version, previous_modes=cur["modes"])

    def remove(self, fid: str, version: str) -> None:
        self.get(fid, version)
        with self.db.transaction() as c:
            c.execute("DELETE FROM firmware_versions WHERE fixture_id=? AND version=?", (fid, version))
            audit.record(self.db, "firmware.remove", fid, version=version)

    def availability(self, fid: str, mode: str) -> dict[str, bool | None]:
        """version -> True/False when the firmware's mode list is recorded, None (unknown) when it is not."""
        key = " ".join(mode.split()).lower()
        out: dict[str, bool | None] = {}
        for v in self.versions(fid):
            out[v["version"]] = (key in [m.lower() for m in v["modes"]]) if v["modes_known"] else None
        return out

    def compare(self, fid: str, a: str, b: str) -> dict:
        va, vb = self.get(fid, a), self.get(fid, b)
        if not (va["modes_known"] and vb["modes_known"]):
            unknown = [v["version"] for v in (va, vb) if not v["modes_known"]]
            return {"status": "UNKNOWN", "unknown": unknown, "added": [], "removed": [], "common": []}
        la, lb = {m.lower(): m for m in va["modes"]}, {m.lower(): m for m in vb["modes"]}
        return {"status": "COMPARED", "unknown": [],
                "added": [lb[k] for k in lb if k not in la],
                "removed": [la[k] for k in la if k not in lb],
                "common": [la[k] for k in la if k in lb]}
