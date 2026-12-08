"""Fixture Discovery over LOCAL sources only (the fixture registry and a local library folder).

Online connectors (GDTF Share, MA, Avolites, ChamSys, ETC/Hog, Fixture.ID) are NOT implemented and return
nothing - synthetic external results are never produced. Every candidate keeps its provenance and trust tier
(local files are UNKNOWN: they are not verified by anyone). Scores rank candidates; they are not proof.
Candidate actions never overwrite a FixtureIR."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from ..adapters.gdtf import import_gdtf
from ..core import fixtureir as fir
from ..core.fingerprint import describe, norm
from ..storage.db import dumps
from . import audit
from .registry import FixtureRegistry, sha256_file

MODES = ("SMART", "IDENTITY", "CHANNELS")
TRUST = ("AUTHORITATIVE", "VERIFIED_OFFICIAL_LIBRARY", "COMMUNITY", "UNKNOWN")
# Connected: GDTF Share (documented REST API, account required). The rest have no public API we could verify.
NOT_CONNECTED = ("MA Fixture Share", "Avolites Fixture Finder", "ChamSys Fixture Finder", "ETC Fixture Library Hub", "Fixture.ID")
ONLINE_SOURCES = NOT_CONNECTED   # kept for the UI text: sources that are NOT available
SHARE_TRUST = {"Manuf.": "VERIFIED_OFFICIAL_LIBRARY", "User": "COMMUNITY"}   # exactly as labelled by the service
DEEP_DEFAULT = 3
WEIGHTS = {"SMART": {"identity": .25, "mode": .15, "dmx": .25, "function": .25, "physical": .05, "rdm": .05},
           "IDENTITY": {"identity": .8, "rdm": .2},
           "CHANNELS": {"mode": .1, "dmx": .45, "function": .45}}


@dataclass
class Candidate:
    source: str            # "registry" | "library"
    ref: str               # fixture id or file path
    label: str
    trust: str
    scores: dict[str, float | None] = field(default_factory=dict)
    overall: float = 0.0
    best_mode: tuple[str, str] | None = None   # (target mode, candidate mode)
    status: str = "NEW"
    id: int | None = None
    sha256: str = ""
    meta: dict = field(default_factory=dict)


def _ratio(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def _seq_ratio(a: list, b: list) -> float:
    if not a and not b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _mode_scores(x: dict, y: dict) -> tuple[float, float]:
    """(dmx structure, semantic) similarity of two modes."""
    n = max(x["channels"], y["channels"]) or 1
    same_count = 1.0 if x["channels"] == y["channels"] else 1 - abs(x["channels"] - y["channels"]) / n
    pos = sum(1 for p, q in zip(x["offsets"], y["offsets"]) if p == q) / n
    resolution = sum(1 for p, q in zip(x["resolutions"], y["resolutions"]) if p == q) / n
    dmx = round(0.4 * same_count + 0.3 * pos + 0.3 * resolution, 4)
    return dmx, round(_seq_ratio([norm(a) for a in x["attributes"]], [norm(a) for a in y["attributes"]]), 4)


def score(target: dict, other: dict) -> tuple[dict[str, float | None], tuple[str, str] | None]:
    ident_parts = [(_ratio(target["manufacturer"], other["manufacturer"]), .4), (_ratio(target["model"], other["model"]), .6)]
    identity = sum(v * w for v, w in ident_parts)
    rdm = None
    if target["rdmManufacturerId"] is not None and other["rdmManufacturerId"] is not None:
        rdm = (0.5 * (target["rdmManufacturerId"] == other["rdmManufacturerId"]) +
               0.5 * (target["rdmDeviceModelId"] == other["rdmDeviceModelId"]))
    best, best_pair, mode_score = (0.0, 0.0), None, 0.0
    for x in target["modes"]:
        for y in other["modes"]:
            dmx, fn = _mode_scores(x, y)
            if dmx * .5 + fn * .5 > best[0] * .5 + best[1] * .5 or best_pair is None:
                best, best_pair = (dmx, fn), (x["name"], y["name"])
    fp_t, fp_o = sorted(m["footprint"] for m in target["modes"]), sorted(m["footprint"] for m in other["modes"])
    mode_score = _seq_ratio(fp_t, fp_o)
    physical = None
    if target["wheels"] or other["wheels"]:
        names = set(target["wheels"]) | set(other["wheels"])
        same = sum(1 for n in names if target["wheels"].get(n) == other["wheels"].get(n))
        physical = same / len(names)
    elif target["geometryCount"] or other["geometryCount"]:
        physical = 1.0 if target["geometryCount"] == other["geometryCount"] else 0.5
    scores = {"identity": round(identity, 4), "mode": round(mode_score, 4), "dmx": best[0], "function": best[1],
              "physical": None if physical is None else round(physical, 4), "rdm": None if rdm is None else round(rdm, 4)}
    return scores, best_pair


def score_listing(target: dict, item: dict) -> dict[str, float | None]:
    """Score from a GDTF Share list entry only (no channel data available without downloading the file)."""
    ident = 0.4 * _ratio(target["manufacturer"], item.get("manufacturer", "")) + 0.6 * _ratio(target["model"], item.get("fixture", ""))
    fp_o = sorted(int(m.get("dmxfootprint", 0)) for m in item.get("modes", []))
    fp_t = sorted(m["footprint"] for m in target["modes"])
    return {"identity": round(ident, 4), "mode": round(_seq_ratio(fp_t, fp_o), 4), "dmx": None, "function": None, "physical": None, "rdm": None}


class PrefetchedShare:
    """Result of the network step (run in a worker thread): list entries + the few files already downloaded."""

    def __init__(self, listing: list[dict], files: dict[int, Path] | None = None, errors: list[str] | None = None):
        self.listing, self.files, self.errors = listing, files or {}, errors or []


def prefetch_share(client, target_ir: dict, mode: str = "SMART", threshold: float = 0.5, deep: int = DEEP_DEFAULT) -> PrefetchedShare:
    """Network part of an online search. Touches no database, so it can run off the UI thread.
    The best ``deep`` entries are downloaded so that their channel structure can be scored for real."""
    listing = client.listing()
    target = describe(target_ir)
    ranked = sorted(listing, key=lambda i: -overall(score_listing(target, i), "IDENTITY" if mode == "IDENTITY" else "SMART"))
    files, errors = {}, []
    if mode != "IDENTITY":
        for item in ranked[:max(deep, 0)]:
            try:
                files[int(item["rid"])] = client.download(int(item["rid"]))
            except Exception as exc:   # one bad file must not fail the search
                errors.append(f"rid {item.get('rid')}: {exc}")
    return PrefetchedShare(listing, files, errors)


def overall(scores: dict, mode: str) -> float:
    w = {k: v for k, v in WEIGHTS[mode].items() if scores.get(k) is not None}
    tot = sum(w.values())
    return round(sum(scores[k] * v for k, v in w.items()) / tot, 4) if tot else 0.0


class Discovery:
    def __init__(self, registry: FixtureRegistry, library_dir: Path | None = None):
        self.reg = registry
        self.library_dir = Path(library_dir) if library_dir else None
        self._cache: dict[tuple, dict | None] = {}
        self.skipped: list[tuple[str, str]] = []   # (file, reason) - broken library files are reported, not hidden
        self.share_errors: list[str] = []
        self.share_client = None                   # logged-in GdtfShareClient, set by the UI; used to (re)download on demand

    # ---- sources
    def _library_docs(self):
        self.skipped = []
        if not self.library_dir or not self.library_dir.is_dir():
            return
        for p in sorted(self.library_dir.rglob("*")):
            if p.suffix.lower() not in (".gdtf", ".json") or not p.is_file():
                continue
            key = (str(p), p.stat().st_mtime_ns, p.stat().st_size)
            if key not in self._cache:
                try:
                    ir = import_gdtf(p) if p.suffix.lower() == ".gdtf" else json.loads(p.read_text(encoding="utf-8"))
                    if p.suffix.lower() == ".json":
                        errs = fir.schema_errors(ir)
                        if errs:
                            raise ValueError("not a valid FixtureIR: " + errs[0])
                    self._cache[key] = ir
                except Exception as exc:
                    self._cache[key] = None
                    self._cache[key + ("err",)] = str(exc)
            if self._cache[key] is None:
                self.skipped.append((p.name, self._cache.get(key + ("err",), "")))
                continue
            yield p, self._cache[key]

    def search(self, fid: str, mode: str = "SMART", threshold: float = 0.5, registry: bool = True, library: bool = True,
               share: PrefetchedShare | None = None) -> list[Candidate]:
        if mode not in MODES:
            raise ValueError(f"unknown search mode {mode}")
        target = describe(self.reg.document(fid))
        out: list[Candidate] = []

        def consider(source: str, ref: str, label: str, ir: dict, sha: str = ""):
            sc, pair = score(target, describe(ir))
            ov = overall(sc, mode)
            if ov >= threshold:
                out.append(Candidate(source, ref, label, "UNKNOWN", sc, ov, pair, sha256=sha))

        if registry:
            for r in self.reg.rows():
                if r.id != fid:
                    consider("registry", r.id, f"{r.manufacturer} — {r.name}", self.reg.document(r.id))
        if library:
            for p, ir in self._library_docs():
                md = ir.get("metadata", {})
                consider("library", str(p), f"{md.get('manufacturer', '')} — {md.get('model', '')} ({p.name})", ir, sha256_file(p))
        if share is not None:
            self.share_errors = list(share.errors)
            for item in share.listing:
                rid = int(item["rid"])
                label = f"{item.get('manufacturer', '')} — {item.get('fixture', '')} ({item.get('revision', '')}) [{item.get('uploader', '?')}]"
                meta = {"rid": rid, "uploader": item.get("uploader"), "revision": item.get("revision"), "rating": item.get("rating"),
                        "uuid": item.get("uuid"), "gdtfVersion": item.get("version"), "deep": False}
                sc, pair = score_listing(target, item), None
                f = share.files.get(rid)
                if f is not None:
                    try:
                        sc, pair = score(target, describe(import_gdtf(f)))
                        meta["deep"], meta["file"] = True, str(f)
                    except Exception as exc:
                        self.share_errors.append(f"rid {rid}: {exc}")
                ov = overall(sc, mode)
                if ov >= threshold:
                    out.append(Candidate("gdtf_share", str(rid), label, SHARE_TRUST.get(item.get("uploader"), "COMMUNITY"), sc, ov, pair, meta=meta))
        out.sort(key=lambda c: (-c.overall, TRUST.index(c.trust), c.label))
        with self.reg.db.transaction() as c:
            c.execute("DELETE FROM discovery_candidates WHERE fixture_id=? AND status='NEW'", (fid,))
            for cand in out:
                cur = c.execute("INSERT INTO discovery_candidates (fixture_id,source,source_ref,label,trust,scores,overall,status,created_at,meta) "
                                "VALUES (?,?,?,?,?,?,?, 'NEW', ?, ?)",
                                (fid, cand.source, cand.ref, cand.label, cand.trust, dumps(cand.scores), cand.overall, audit.now(), dumps(cand.meta)))
                cand.id = cur.lastrowid
            c.execute("UPDATE fixtures SET discovery_status=? WHERE id=?", ("FOUND" if out else "NO_MATCH", fid))
            audit.record(self.reg.db, "discovery.search", fid, mode=mode, threshold=threshold, found=len(out), skipped=len(self.skipped), online=share is not None)
        return out

    # ---- candidate actions (never overwrite FixtureIR)
    def _row(self, cid: int):
        row = self.reg.db.conn.execute("SELECT * FROM discovery_candidates WHERE id=?", (cid,)).fetchone()
        if not row:
            raise KeyError(cid)
        return row

    def _share_file(self, row) -> Path:
        meta = json.loads(row["meta"])
        f = Path(meta["file"]) if meta.get("file") else None
        if f and f.exists():
            return f
        if self.share_client is None:
            raise ValueError("DISC-002: sign in to GDTF Share to download this file")
        return self.share_client.download(int(row["source_ref"]))

    def candidate_document(self, cid: int) -> dict:
        row = self._row(cid)
        if row["source"] == "registry":
            return self.reg.document(row["source_ref"])
        if row["source"] == "gdtf_share":
            return import_gdtf(self._share_file(row))
        p = Path(row["source_ref"])
        return import_gdtf(p) if p.suffix.lower() == ".gdtf" else json.loads(p.read_text(encoding="utf-8"))

    def _set(self, cid: int, status: str, action: str, **detail):
        row = self._row(cid)
        with self.reg.db.transaction() as c:
            c.execute("UPDATE discovery_candidates SET status=? WHERE id=?", (status, cid))
            audit.record(self.reg.db, action, row["fixture_id"], candidate=row["label"], source=row["source"], trust=row["trust"], **detail)

    def use_as_evidence(self, cid: int) -> None:
        """Records the candidate as evidence only. It does not raise confidence or lifecycle state by itself."""
        self._set(cid, "EVIDENCE", "discovery.evidence")

    def reject(self, cid: int) -> None:
        self._set(cid, "REJECTED", "discovery.reject")

    def import_to_sandbox(self, cid: int) -> str:
        """Imports the candidate as a NEW fixture (DRAFT). The target fixture is never touched."""
        row = self._row(cid)
        if row["source"] == "registry":
            raise ValueError("DISC-001: a registry candidate is already in the registry")
        p = self._share_file(row) if row["source"] == "gdtf_share" else Path(row["source_ref"])
        new = (self.reg.import_gdtf(p) if p.suffix.lower() == ".gdtf" else
               self.reg.add_document(json.loads(p.read_text(encoding="utf-8")), source_format="FIXTUREIR", source_name=p.name, source_sha256=sha256_file(p)))
        self.reg.set_state(new, "DRAFT", reason=f"discovery sandbox import for {row['fixture_id']}")
        origin = {"origin": f"GDTF Share rid {row['source_ref']}", "uploader": json.loads(row["meta"]).get("uploader")} if row["source"] == "gdtf_share" else {}
        self._set(cid, "IMPORTED", "discovery.import", imported=new, **origin)
        return new

    def candidates(self, fid: str) -> list[dict]:
        return [dict(r) | {"scores": json.loads(r["scores"]), "meta": json.loads(r["meta"])} for r in
                self.reg.db.conn.execute("SELECT * FROM discovery_candidates WHERE fixture_id=? ORDER BY overall DESC, id", (fid,))]
