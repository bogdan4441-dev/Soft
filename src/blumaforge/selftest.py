"""Headless self-check for the frozen executable: ``B-LumaForge.exe --self-test result.json``.
Exercises resources, schemas, DB migration, synthetic GDTF import/validate/convert and (if available) Qt window creation."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path

SYNTH = ('<?xml version="1.0"?><GDTF DataVersion="1.2"><FixtureType Name="Self" ShortName="Self" LongName="Self" Manufacturer="SelfTest" Description="" '
         'FixtureTypeID="00000000-0000-0000-0000-00000000ffff"><AttributeDefinitions><ActivationGroups/><FeatureGroups><FeatureGroup Name="G" Pretty="G">'
         '<Feature Name="F"/></FeatureGroup></FeatureGroups><Attributes><Attribute Name="Dimmer" Pretty="Dimmer" Feature="G.F"/></Attributes></AttributeDefinitions>'
         '<Geometries><Geometry Name="Body"/></Geometries><DMXModes><DMXMode Name="1ch" Geometry="Body"><DMXChannels><DMXChannel Offset="1" DMXBreak="1" Geometry="Body">'
         '<LogicalChannel Attribute="Dimmer"><ChannelFunction Name="Dimmer" Attribute="Dimmer" DMXFrom="0/1"/></LogicalChannel></DMXChannel></DMXChannels></DMXMode></DMXModes>'
         '</FixtureType></GDTF>')


def _tiny_pdf() -> bytes:
    """Hand-built one-page PDF with a text-only DMX channel list (no reportlab needed in the frozen app)."""
    lines = ["DMX channel list - 2CH mode", "1 Dimmer", "0-255 Intensity", "2 Zoom"]
    stream = "BT /F1 12 Tf 72 740 Td 16 TL " + " ".join(f"({l}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def run(result_path: str | None = None) -> int:
    checks: dict[str, str] = {}
    ok = True

    def check(name, fn):
        nonlocal ok
        try:
            fn(); checks[name] = "ok"
        except Exception:
            ok = False; checks[name] = traceback.format_exc(limit=3)

    tmp = Path(tempfile.mkdtemp(prefix="blumaforge-selftest-"))
    os.environ["BLUMAFORGE_HOME"] = str(tmp / "home")

    def resources():
        from .paths import resource_root
        for rel in ("schemas/fixtureir.v3.2-G.schema.json", "schemas/fixture-conversion.v1.schema.json", "registries/conversion-adapter-registry.v1.json",
                    "resources/i18n/uk.json", "resources/i18n/en.json", "resources/i18n/validation.uk.json", "resources/licenses/uk.txt", "THIRD_PARTY_NOTICES.md"):
            assert (resource_root() / rel).is_file(), rel

    def pipeline():
        from .app import create_context
        from .services.conversion import convert
        ctx = create_context()
        src = tmp / "self.gdtf"
        with zipfile.ZipFile(src, "w") as z:
            z.writestr("description.xml", SYNTH)
        fid = ctx.registry.import_gdtf(src)
        assert ctx.registry.rows()[0].mode_count == 1
        s = convert(src, "GDTF", "GDTF", tmp / "out.gdtf")
        assert s["status"] in ("ROUNDTRIP_VERIFIED", "COMPLETED", "COMPLETED_WITH_WARNINGS"), s["status"]
        ctx.db.close()

    def pdf():
        from .services.pdf_extract import extract
        f = tmp / "t.pdf"
        f.write_bytes(_tiny_pdf())
        cands = extract(f)
        assert len(cands) == 1 and [c.name for c in cands[0].channels] == ["Dimmer", "Zoom"], cands

    def gui():
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen" if sys.platform != "win32" else os.environ.get("QT_QPA_PLATFORM", "windows"))
        from PySide6.QtWidgets import QApplication
        from .app import create_context
        from .ui.main_window import MainWindow
        app = QApplication.instance() or QApplication([])
        ctx = create_context()
        w = MainWindow(ctx)
        assert w.nav.count() >= 14
        ctx.db.close()

    check("resources", resources); check("pipeline", pipeline); check("pdf", pdf); check("gui", gui)
    out = {"ok": ok, "checks": checks, "python": sys.version.split()[0], "frozen": bool(getattr(sys, "frozen", False))}
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if result_path:
        Path(result_path).write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0 if ok else 1
