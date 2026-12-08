"""Turn reviewed PDF-extraction drafts into a FixtureIR document. The result is always marked as PDF-derived
(provenance + conversion warning PDF-EXTRACT-001) and is created as a NEW fixture; nothing is overwritten."""
from __future__ import annotations

import re
from pathlib import Path

from .. import FIXTUREIR_VERSION
from . import audit
from .pdf_extract import ChannelDraft, Range

PDF_FORMAT = "PDF_MANUAL"


def _slug(text: str, fallback: str = "x") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or fallback


def _scaled(ch: ChannelDraft) -> list[Range]:
    """Ranges from manuals are 0..255 per 8-bit step; expand them to the channel's resolution (GDTF 'n/1' semantics)."""
    top = (1 << ch.bits) - 1
    if not ch.ranges:
        return [Range(0, top, ch.name)]
    if ch.bits == 8:
        return [Range(r.lo, r.hi, r.label) for r in ch.ranges]
    mult = 1 << (ch.bits - 8)
    return [Range(r.lo * mult, min(top, r.hi * mult + mult - 1), r.label) if r.hi <= 255 else Range(r.lo, min(top, r.hi), r.label) for r in ch.ranges]


def build_fixtureir(manufacturer: str, model: str, modes: list[tuple[str, list[ChannelDraft]]], *,
                    source_name: str, source_sha256: str, extra_warnings: list[str] | None = None, source_format: str = PDF_FORMAT) -> dict:
    if not modes or not any(chs for _n, chs in modes):
        raise ValueError("PDF-IMPORT-001: no channels to import")
    attrs: dict[str, dict] = {}
    logical, functions, ir_modes, warnings, evidence = [], [], [], [], []
    seen_modes: set[str] = set()
    for mi, (mode_name, chans) in enumerate(modes, 1):
        base = mode_name.strip() or f"Mode {mi}"
        name, n = base, 2
        while name in seen_modes:
            name, n = f"{base} ({n})", n + 1
        seen_modes.add(name)
        mid = f"mode-{mi}-{_slug(name)}"
        ir_ch = []
        for ci, ch in enumerate(chans, 1):
            attr = ch.attribute or "NoFeature"
            if attr != "NoFeature":
                attrs.setdefault(attr, {"id": _slug(attr), "name": attr, "prettyName": attr, "featureRef": "Imported.Imported"})
            chid, lcid = f"{mid}-ch-{ci}", f"{mid}-ch-{ci}-lc-1"
            fn_ids = []
            for ri, rg in enumerate(_scaled(ch), 1):
                fid = f"{lcid}-fn-{ri}"
                fn_ids.append(fid)
                functions.append({"id": fid, "name": rg.label or ch.name, "attributeRef": attr, "dmxFrom": rg.lo, "dmxTo": rg.hi,
                                  "resolution": f"BIT_{ch.bits}"})
            logical.append({"id": lcid, "attributeRef": attr, "functionIds": fn_ids})
            ir_ch.append({"id": chid, "resolution": f"BIT_{ch.bits}", "offset": list(ch.offsets), "dmxBreak": "1", "geometryRef": "Body",
                          "logicalChannelIds": [lcid]})
            evidence.append({"mode": name, "offset": list(ch.offsets), "channel": ch.name, "page": ch.page,
                             "method": "ai-inferred" if any(n.startswith("AI-INFERRED") for n in ch.notes) else ("heuristic-pdf" if source_format == PDF_FORMAT else "structured-import" if source_format == "DOCUMENT_D4" else "heuristic-table"), "notes": list(ch.notes)})
            for note in ch.notes:
                code, _, msg = note.partition(": ")
                warnings.append({"code": code, "path": f"{name}/ch{ch.offsets[0]}", "message": msg or note})
        ir_modes.append({"id": mid, "name": name, "geometryRef": "Body", "channels": ir_ch,
                         "footprint": max((o for c in chans for o in c.offsets), default=0)})
    warnings.insert(0, {"code": "PDF-EXTRACT-001" if source_format == PDF_FORMAT else "DOC-EXTRACT-001", "path": "",
                        "message": "Extracted heuristically from a " + ("PDF manual" if source_format == PDF_FORMAT else "source document")
                        + "; verify every channel against the manufacturer's manual and the physical fixture."})
    warnings += [{"code": "PDF-EXTRACT-NOTE", "path": "", "message": w} for w in (extra_warnings or [])]
    return {
        "schemaVersion": FIXTUREIR_VERSION,
        "metadata": {"manufacturer": manufacturer.strip(), "model": model.strip(), "shortName": model.strip(), "longName": model.strip(),
                     "description": "Draft extracted from PDF manual", "sourceFormat": source_format},
        "definitions": {"activationGroups": [], "featureGroups": [{"id": "imported", "name": "Imported"}],
                        "features": [{"id": "imported-imported", "groupId": "imported", "name": "Imported"}], "attributes": list(attrs.values())},
        "physicalModel": {"geometries": [{"id": "body", "name": "Body", "type": "GEOMETRY"}], "physicalWheels": []},
        "runtimeModel": {"logicalChannels": logical, "channelFunctions": functions, "channelSets": [], "controlOperations": [], "dependencies": []},
        "controlSources": {"sources": []},
        "variants": [{"id": "variant-standard", "name": "Standard", "modes": ir_modes}],
        "relations": [], "protocols": {},
        "conversion": {"warnings": warnings, "resources": []},
        "provenance": {"sources": [{"format": source_format, "fileName": source_name, "sha256": source_sha256, "importedAt": audit.now()}], "evidence": evidence},
    }


def create_fixture_from_pdf(registry, manual_id: int, manufacturer: str, model: str, modes: list[tuple[str, list[ChannelDraft]]]) -> str:
    """Create a new fixture from reviewed drafts and attach the source manual to it. Returns the new fixture id."""
    row = registry.db.conn.execute("SELECT * FROM fixture_manuals WHERE id=?", (manual_id,)).fetchone()
    if not row:
        raise KeyError(manual_id)
    if not manufacturer.strip() or not model.strip():
        raise ValueError("PDF-IMPORT-002: manufacturer and model are required")
    ir = build_fixtureir(manufacturer, model, modes, source_name=row["file_name"], source_sha256=row["sha256"])
    fid = registry.add_document(ir, source_format=PDF_FORMAT, source_name=row["file_name"], source_sha256=row["sha256"])
    registry.add_manual(fid, row["stored_path"])
    audit.record(registry.db, "fixture.from_pdf", fid, manual=row["file_name"], modes=[m for m, _ in modes], method="heuristic")
    return fid


def create_fixture_from_pdf_file(registry, path: str, manufacturer: str, model: str, modes: list[tuple[str, list[ChannelDraft]]]) -> str:
    """Create a fixture from scratch out of a source file that is not attached to any fixture yet
    (PDF, CSV/TSV/TXT, XLSX or DOCX). A PDF is also stored as the new fixture's manual; the original file is only read."""
    from .registry import sha256_file
    if not manufacturer.strip() or not model.strip():
        raise ValueError("PDF-IMPORT-002: manufacturer and model are required")
    p = Path(path)
    is_pdf = p.suffix.lower() == ".pdf"
    fmt = PDF_FORMAT if is_pdf else "DOCUMENT_" + p.suffix.lower().lstrip(".").upper()
    digest = sha256_file(p)
    ir = build_fixtureir(manufacturer, model, modes, source_name=p.name, source_sha256=digest, source_format=fmt)
    fid = registry.add_document(ir, source_format=fmt, source_name=p.name, source_sha256=digest)
    if is_pdf:
        try:
            registry.add_manual(fid, p)  # validates %PDF- header and size
        except Exception:
            registry.delete(fid)
            raise
    audit.record(registry.db, "fixture.from_pdf" if is_pdf else "fixture.from_document", fid, manual=p.name,
                 modes=[m for m, _ in modes], method="heuristic", scratch=True)
    return fid
