"""Conversion service: Source -> FixtureIR -> Validation -> Exporter -> Target, with gates and round-trip proof.
Lossy conversion is never reported as PASS; the original source file is only ever read."""
from __future__ import annotations

import hashlib
import json
import tempfile
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .. import FIXTUREIR_VERSION
from ..adapters import registry as adapters
from ..adapters.gdtf import export_gdtf, import_gdtf
from ..core import diff, fixtureir as fir
from ..paths import resource_root
from ..validation import engine
from . import audit

ADAPTER_VERSION = "gdtf-reference-0.2"
_SCHEMA = None


class UnsupportedFormat(Exception):
    """Raised for PLANNED / RESEARCH_REQUIRED adapters (CONV-UNSUPPORTED-001) or unknown ones (-002)."""

    def __init__(self, code: str, fmt: str, message: str):
        super().__init__(message)
        self.code, self.format = code, fmt


def _schema():
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = json.loads((resource_root() / "schemas" / "fixture-conversion.v1.schema.json").read_text(encoding="utf-8"))
    return _SCHEMA


def _sha(path: Path) -> dict:
    h = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"algorithm": "SHA256", "value": h}


def _check_adapter(fmt: str, direction: str) -> None:
    info = adapters.load().get(fmt)
    if info is None:
        raise UnsupportedFormat("CONV-UNSUPPORTED-002", fmt, f"Unknown format: {fmt}")
    if not info.can(direction):
        status = info.import_status if direction == "import" else info.export_status
        raise UnsupportedFormat("CONV-UNSUPPORTED-001", fmt, f"{fmt} {direction} is {status}; no working adapter.")


def _load(path: Path, fmt: str) -> dict:
    _check_adapter(fmt, "import")
    if fmt == "GDTF":
        return import_gdtf(path)
    if fmt == "FIXTUREIR":
        return json.loads(path.read_text(encoding="utf-8"))
    raise UnsupportedFormat("CONV-UNSUPPORTED-001", fmt, f"No importer for {fmt}")


def _write(ir: dict, path: Path, fmt: str) -> None:
    _check_adapter(fmt, "export")
    if fmt == "GDTF":
        export_gdtf(ir, path)
    elif fmt == "FIXTUREIR":
        path.write_text(json.dumps(ir, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        raise UnsupportedFormat("CONV-UNSUPPORTED-001", fmt, f"No exporter for {fmt}")


def convert(source: str | Path, source_format: str, target_format: str, output: str | Path) -> dict:
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve():
        raise ValueError("CONV-008: output must differ from the immutable source file")
    ir = _load(source, source_format)
    return convert_document(ir, source_format, target_format, output, source_name=source.name, source_digest=_sha(source))


def convert_document(ir: dict, source_format: str, target_format: str, output: str | Path, *,
                     source_name: str | None = None, source_digest: dict | None = None) -> dict:
    output = Path(output)
    _check_adapter(target_format, "export")
    issues: list[dict] = []
    session = {
        "conversionId": "conv-" + uuid.uuid4().hex[:12],
        "source": {"format": source_format, **({"fileName": source_name} if source_name else {}), **({"digest": source_digest} if source_digest else {}),
                   "adapterVersion": ADAPTER_VERSION},
        "target": {"format": target_format, "fileName": output.name, "adapterVersion": ADAPTER_VERSION},
        "fixtureIrVersion": FIXTUREIR_VERSION,
        "status": "IMPORTED", "compatibility": {"score": 0.0, "features": []},
        "mappings": [], "issues": issues, "audit": [{"action": "conversion.start", "timestamp": audit.now(), "actor": "user"}],
    }

    report = engine.validate(ir)
    if report["status"] == "ERROR":  # CONV-001: invalid source never converts
        issues.append({"code": "CONV-SOURCE-INVALID", "severity": "BLOCKING", "message": f"Source FixtureIR has {report['summary']['ERROR']} validation error(s)."})
        session["status"] = "SOURCE_INVALID"
        return _finish(session)

    _write(ir, output, target_format)
    session["target"]["digest"] = _sha(output)

    # Round-trip proof: re-import the produced file and compare semantically
    back = _load(output, target_format) if target_format in ("GDTF", "FIXTUREIR") else None
    rt = {"status": "NOT_RUN", "semanticFidelity": 0.0, "differences": 0}
    if back is not None:
        res = diff.compare(ir, back, gdtf_defaults=(target_format == "GDTF"))
        n = len(res["differences"])
        rt = {"status": "PASS" if n == 0 else "WARNING", "semanticFidelity": round(res["semanticFidelity"], 4), "differences": n}
        for d in res["differences"][:20]:
            issues.append({"code": "CONV-ROUNDTRIP-001", "severity": "MEDIUM", "path": d["path"], "message": f"Round-trip difference ({d['state']}) at {d['path']}"})
    session["roundtrip"] = rt

    warns = [w for w in ir.get("conversion", {}).get("warnings", [])]
    for w in warns:
        issues.append({"code": "CONV-LOSSY-001", "severity": "LOW", "path": w.get("path", ""), "message": w.get("message", "Partially mapped") or "Partially mapped"})
    if target_format == "GDTF":
        issues.append({"code": "CONV-DEFAULTS-001", "severity": "INFO", "message": "GDTF default physical range (0..1) was materialized on export and treated as equal on comparison."})

    lossy = any(i["severity"] in ("LOW", "MEDIUM", "HIGH") for i in issues)
    score = rt["semanticFidelity"] if back is not None else 0.0
    session["compatibility"] = {"score": score, "features": [
        {"path": i["path"], "status": "DEGRADED", "reason": i["message"]} for i in issues if i.get("path") and i["severity"] != "INFO"]}
    if rt["status"] == "PASS" and not lossy:
        session["status"] = "ROUNDTRIP_VERIFIED"
    elif lossy or rt["status"] == "WARNING":
        session["status"] = "COMPLETED_WITH_WARNINGS"
    else:
        session["status"] = "COMPLETED"
    return _finish(session)


def _finish(session: dict) -> dict:
    session["audit"].append({"action": f"conversion.{session['status'].lower()}", "timestamp": audit.now(), "actor": "user"})
    errs = [e.message for e in Draft202012Validator(_schema(), format_checker=FormatChecker()).iter_errors(session)]
    if errs:  # a session that violates its own schema is a bug, never silently emitted
        raise RuntimeError("Conversion session violates schema: " + "; ".join(errs[:3]))
    return session
