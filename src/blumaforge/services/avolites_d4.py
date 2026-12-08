"""Avolites personality (.d4, XML) reader: Fixture > Control > Attribute > Function (DMX ranges), Mode > Include > Attribute (ChannelOffset).
Read-only import into the same mode-candidate structure as documents. ChamSys .hed is NOT supported: it is a binary/obfuscated format."""
from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

from .pdf_extract import Candidate, ChannelDraft, ExtractionError, Range, _finish

MAX_BYTES = 20 * 1024 * 1024


def _root(path: Path) -> ET.Element:
    if path.stat().st_size > MAX_BYTES:
        raise ExtractionError("DOC-SIZE", "The file is too large")
    raw = path.read_bytes()
    if raw[:4] == b"Rar!" or b"<Fixture" not in raw[:4096]:
        raise ExtractionError("D4-FORMAT", "Not an Avolites .d4 personality (XML <Fixture> not found)")
    try:
        # defusedxml-style hardening: no DTD/entities are used by .d4, refuse them outright
        if b"<!DOCTYPE" in raw[:4096] or b"<!ENTITY" in raw[:65536]:
            raise ExtractionError("D4-FORMAT", "DTD/entities are not allowed in .d4 files")
        return ET.fromstring(raw.decode("utf-8-sig", "replace").encode("utf-8"))
    except ET.ParseError as exc:
        raise ExtractionError("D4-FORMAT", f"Invalid XML: {exc}") from exc


def identity(path: str | Path) -> tuple[str, str]:
    """(manufacturer, model) from the .d4 root, or ('', '') when unreadable."""
    try:
        r = _root(Path(path))
        return r.get("Company", ""), r.get("Name", "")
    except ExtractionError:
        return "", ""


def _dmx(text: str, size: int) -> tuple[int, int] | None:
    a, sep, b = (text or "").partition("~")
    try:
        lo, hi = int(a), int(b if sep else a)
    except ValueError:
        return None
    lo, hi = min(lo, hi), max(lo, hi)
    if size >= 2:                  # 16-bit attribute: keep the coarse byte range
        lo, hi = lo >> 8, min(255, hi >> 8)
    return lo, min(hi, 255)


def candidates(path: str | Path) -> list[Candidate]:
    path = Path(path)
    root = _root(path)
    attrs = {}
    for a in root.findall("./Control/Attribute"):
        size = int(a.get("Size") or 1) if (a.get("Size") or "1").isdigit() else 1
        funcs = []
        for f in a.findall("Function"):
            r = _dmx(f.get("Dmx", ""), size)
            if r:
                funcs.append(Range(r[0], r[1], f.get("Name", "")))
        attrs[a.get("ID", "")] = (a.get("Name") or a.get("ID", ""), funcs)
    out: list[Candidate] = []
    for m in root.findall("Mode"):
        chans: list[ChannelDraft] = []
        for inc in m.findall("./Include/Attribute"):
            spec = inc.get("ChannelOffset")
            if not spec:
                continue          # function-only attributes (e.g. wheel selectors) occupy no DMX channel
            try:
                offs = [int(x) for x in spec.split(",") if x.strip()]
            except ValueError:
                continue
            if not offs:
                continue
            aid = inc.get("ID", "")
            name, funcs = attrs.get(aid, (aid, []))
            c = ChannelDraft(sorted(offs), name or aid or f"Channel {offs[0]}", ranges=list(funcs), heading=m.get("Name", ""))
            c.notes.append(f"D4-ATTR: Avolites attribute '{aid}'")
            chans.append(c)
        if not chans:
            continue
        chans.sort(key=lambda c: c.offsets[0])
        cand = Candidate(m.get("Name") or f"Mode {len(out) + 1}", [_finish(c) for c in chans])
        cand.warnings.insert(0, "D4-IMPORT-001: imported from an Avolites .d4 personality; attributes are mapped to GDTF by name — verify against the fixture")
        out.append(cand)
    if not out:
        raise ExtractionError("DOC-NO-CHANNELS", "No DMX modes were found in the .d4 file")
    return out
