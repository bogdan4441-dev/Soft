"""Semantic diff over FixtureIR projections (ids and generated names are ignored)."""
from __future__ import annotations

from . import fixtureir as fir

MATCH, CONFLICT = "MATCH", "CONFLICT"
MISSING_LEFT, MISSING_RIGHT = "MISSING_LEFT", "MISSING_RIGHT"
RANGE_DIFFERENCE, SEMANTIC_DIFFERENCE, RESOLUTION_DIFFERENCE = "RANGE_DIFFERENCE", "SEMANTIC_DIFFERENCE", "RESOLUTION_DIFFERENCE"
GDTF_PHYSICAL_DEFAULT = (0.0, 1.0)  # GDTF ChannelFunction PhysicalFrom/PhysicalTo defaults (verify against the 1.2 spec)


def project(ir: dict, gdtf_defaults: bool = False) -> dict[str, object]:
    """Flatten the semantics that must survive conversion into path -> value.
    ``gdtf_defaults``: a writer that materializes GDTF's default physical range is not a semantic difference."""
    p: dict[str, object] = {}
    md = ir.get("metadata", {})
    p["metadata.manufacturer"] = md.get("manufacturer")
    p["metadata.model"] = md.get("model")
    idx = fir.index(ir)
    for m in fir.iter_modes(ir):
        mp = f"mode[{m.get('name')}]"
        p[f"{mp}.footprint"] = m.get("footprint")
        for n, ch in enumerate(m.get("channels", []), 1):
            cp = f"{mp}.ch[{n}]"
            p[f"{cp}.resolution"] = ch.get("resolution")
            p[f"{cp}.offset"] = tuple(ch.get("offset", []))
            p[f"{cp}.dmxBreak"] = str(ch.get("dmxBreak"))
            for li, (lc, fn) in enumerate(fir.channel_functions(ir, ch, idx), 1):
                fp = f"{cp}.fn[{li}]"
                p[f"{fp}.attribute"] = fn.get("attributeRef")
                p[f"{fp}.name"] = fn.get("name")
                p[f"{fp}.dmxRange"] = (fn.get("dmxFrom"), fn.get("dmxTo"))
                pf, pt = fn.get("physicalFrom"), fn.get("physicalTo")
                if gdtf_defaults:
                    pf = GDTF_PHYSICAL_DEFAULT[0] if pf is None else pf
                    pt = GDTF_PHYSICAL_DEFAULT[1] if pt is None else pt
                p[f"{fp}.physicalRange"] = (pf, pt)
                for extra in ("default", "highlight"):
                    if fn.get(extra) is not None:
                        p[f"{fp}.{extra}"] = fn[extra]
                p[f"{fp}.wheel"] = fn.get("wheelRef")
                for si, sid in enumerate(fn.get("channelSetIds", []), 1):
                    s = idx["sets"].get(sid, {})
                    p[f"{fp}.set[{si}]"] = (s.get("name"), s.get("dmxFrom"), s.get("dmxTo"))
    for w in ir.get("physicalModel", {}).get("physicalWheels", []):
        p[f"wheel[{w.get('name')}].slots"] = tuple((s.get("name"), s.get("color")) for s in w.get("slots", []))
    for g in ir.get("physicalModel", {}).get("geometries", []):
        p[f"geometry[{g.get('name')}]"] = (g.get("type"), g.get("parentId"))
    rdm = ir.get("protocols", {}).get("rdm")
    if rdm:
        p["rdm.manufacturerId"] = rdm.get("manufacturerId")
        p["rdm.deviceModelId"] = rdm.get("deviceModelId")
        for sv in rdm.get("softwareVersions", []):
            p[f"rdm.sw[{sv.get('value')}]"] = tuple((x.get("value"), x.get("dmxModeRef")) for x in sv.get("personalities", []))
    return p


def _state(path: str) -> str:
    if path.endswith(("dmxRange", "physicalRange")) or ".set[" in path:
        return RANGE_DIFFERENCE
    if path.endswith("resolution") or path.endswith(".offset"):
        return RESOLUTION_DIFFERENCE
    return SEMANTIC_DIFFERENCE


LEVELS = ("META", "MODE", "CHANNEL", "FINE", "ATTRIBUTE", "FUNCTION", "DMX_RANGE", "DEFAULT", "PHYSICAL", "WHEEL", "GEOMETRY", "RDM")


def level(path: str, left=None, right=None) -> str:
    """Comparison level of a path (Mode / Channel / Attribute / Function / DMX range / Default / Physical /
    Wheel slot / Fine topology)."""
    if path.startswith("metadata."):
        return "META"
    if path.startswith("rdm."):
        return "RDM"
    if path.startswith("geometry["):
        return "GEOMETRY"
    if path.startswith("wheel[") or path.endswith(".wheel"):
        return "WHEEL"
    if path.endswith(".footprint"):
        return "MODE"
    if path.endswith(".offset"):
        return "FINE" if max(len(left or ()), len(right or ())) > 1 else "CHANNEL"
    if path.endswith(".resolution"):
        return "FINE"
    if path.endswith(".dmxBreak"):
        return "CHANNEL"
    if path.endswith((".attribute", ".name")):
        return "ATTRIBUTE" if path.endswith(".attribute") else "FUNCTION"
    if path.endswith(("dmxRange",)) or ".set[" in path:
        return "DMX_RANGE"
    if path.endswith((".default", ".highlight")):
        return "DEFAULT"
    if path.endswith("physicalRange"):
        return "PHYSICAL"
    return "CHANNEL"


def _restrict(proj: dict, mode: str) -> dict:
    """Keep one mode only, with its name replaced by ``*`` so differently named modes can be compared."""
    pre = f"mode[{mode}]"
    return {"mode[*]" + k[len(pre):]: v for k, v in proj.items() if k.startswith(pre + ".")}


def compare(left: dict, right: dict, gdtf_defaults: bool = False, mode_left: str | None = None, mode_right: str | None = None) -> dict:
    a, b = project(left, gdtf_defaults), project(right, gdtf_defaults)
    if mode_left is not None or mode_right is not None:  # Mode A <-> Mode B
        names_l, names_r = fir.mode_names(left), fir.mode_names(right)
        a = _restrict(a, mode_left if mode_left is not None else names_l[0])
        b = _restrict(b, mode_right if mode_right is not None else names_r[0])
    diffs = []
    for path in sorted(a.keys() | b.keys()):
        if path not in b:
            diffs.append({"path": path, "state": MISSING_RIGHT, "left": a[path], "right": None})
        elif path not in a:
            diffs.append({"path": path, "state": MISSING_LEFT, "left": None, "right": b[path]})
        elif a[path] != b[path]:
            diffs.append({"path": path, "state": _state(path), "left": a[path], "right": b[path]})
    for d in diffs:
        d["level"] = level(d["path"], d["left"], d["right"])
    total = len(a.keys() | b.keys()) or 1
    by_state: dict[str, int] = {}
    by_level: dict[str, int] = {}
    for d in diffs:
        by_state[d["state"]] = by_state.get(d["state"], 0) + 1
        by_level[d["level"]] = by_level.get(d["level"], 0) + 1
    return {"compared": total, "differences": diffs, "semanticFidelity": round(1 - len(diffs) / total, 4),
            "byState": by_state, "byLevel": by_level, "matches": total - len(diffs)}


def filter_differences(res: dict, state: str | None = None, lvl: str | None = None) -> list[dict]:
    return [d for d in res["differences"] if (not state or d["state"] == state) and (not lvl or d["level"] == lvl)]
