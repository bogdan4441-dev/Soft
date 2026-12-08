"""Fixture Fingerprint: DERIVED data (never stored as truth, never edited). Built from a FixtureIR document."""
from __future__ import annotations

import re

from . import fixtureir as fir


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9а-яіїєґ]", "", (text or "").lower())


def describe(ir: dict) -> dict:
    md = ir.get("metadata", {})
    rdm = ir.get("protocols", {}).get("rdm") or {}
    idx = fir.index(ir)
    modes = []
    for m in fir.iter_modes(ir):
        seq, res, offs = [], [], []
        for ch in m.get("channels", []):
            fns = fir.channel_functions(ir, ch, idx)
            attrs = [lc.get("attributeRef") for lc, _ in fns] or [ch.get("name") or ""]
            seq.append(attrs[0] or "")
            res.append(ch.get("resolution", "BIT_8"))
            offs.append(tuple(ch.get("offset", [])))
        modes.append({"name": m.get("name", ""), "footprint": int(m.get("footprint", 0)), "channels": len(seq),
                      "attributes": seq, "resolutions": res, "offsets": offs,
                      "fine": [len(o) > 1 for o in offs]})
    pm = ir.get("physicalModel", {})
    return {
        "manufacturer": md.get("manufacturer", ""), "model": md.get("model", ""),
        "rdmManufacturerId": rdm.get("manufacturerId"), "rdmDeviceModelId": rdm.get("deviceModelId"),
        "firmware": sorted(s["value"] for s in rdm.get("softwareVersions", []) if s.get("value") is not None),
        "modes": modes,
        "wheels": {w.get("name", ""): len(w.get("slots", [])) for w in pm.get("physicalWheels", [])},
        "geometryCount": len(pm.get("geometries", [])),
        "pixels": 0,  # pixel/cell topology is not modelled yet; kept explicit instead of guessed
    }
