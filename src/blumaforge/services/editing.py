"""Pure edit operations on a FixtureIR working copy. Every function takes an IR, returns a NEW IR
(the input is never mutated) and raises ``EditError`` with a stable code on invalid input.

Rules kept here (not in the UI): DMX ranges are never altered silently (CONV-010) - ranges change only
through ``set_function_range``; ``modeCount`` is never stored; fine/coarse topology is derived from the
offset list, so ``resolution`` always follows ``len(offset)``."""
from __future__ import annotations

import copy
import re

from ..core import fixtureir as fir

ATTR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.]*$")
RES_OK = {1: "BIT_8", 2: "BIT_16", 3: "BIT_24", 4: "BIT_32"}


class EditError(ValueError):
    def __init__(self, code: str, msg: str):
        super().__init__(f"{code}: {msg}")
        self.code, self.msg = code, msg


def _mode(ir: dict, name: str) -> dict:
    for m in fir.iter_modes(ir):
        if m.get("name") == name:
            return m
    raise EditError("EDIT-001", f"unknown mode '{name}'")


def _chan(mode: dict, n: int) -> dict:
    if not 1 <= n <= len(mode.get("channels", [])):
        raise EditError("EDIT-002", f"channel {n} does not exist in mode '{mode.get('name')}'")
    return mode["channels"][n - 1]


def _clean_offsets(offsets) -> list[int]:
    try:
        offs = [int(o) for o in offsets]
    except (TypeError, ValueError):
        raise EditError("EDIT-003", "offsets must be integers") from None
    if not 1 <= len(offs) <= 4:
        raise EditError("EDIT-003", "a channel has 1-4 offsets (8-32 bit)")
    if any(not 1 <= o <= 512 for o in offs):
        raise EditError("EDIT-003", "offsets must be within 1-512")
    if len(set(offs)) != len(offs):
        raise EditError("EDIT-003", "offsets of one channel must be different")
    return offs


def parse_offsets(text: str) -> list[int]:
    parts = [p for p in re.split(r"[,\s;+]+", text.strip()) if p]
    if not parts:
        raise EditError("EDIT-003", "empty offsets")
    return _clean_offsets(parts)


def _recalc_footprint(mode: dict) -> None:
    top = max((o for c in mode.get("channels", []) for o in c.get("offset", [])), default=0)
    mode["footprint"] = top


def _uid(ir: dict, base: str) -> str:
    taken = {x["id"] for k in ("logicalChannels", "channelFunctions", "channelSets") for x in ir["runtimeModel"].get(k, [])}
    taken |= {c["id"] for m in fir.iter_modes(ir) for c in m.get("channels", [])}
    i = 1
    while f"{base}-{i}" in taken:
        i += 1
    return f"{base}-{i}"


# ---------------------------------------------------------------- operations
def rename_mode(ir: dict, mode: str, new_name: str) -> dict:
    new_name = (new_name or "").strip()
    if not new_name:
        raise EditError("EDIT-004", "mode name is empty")
    if new_name != mode and new_name in fir.mode_names(ir):
        raise EditError("EDIT-004", f"mode '{new_name}' already exists")
    out = copy.deepcopy(ir)
    _mode(out, mode)["name"] = new_name
    for sv in out.get("protocols", {}).get("rdm", {}).get("softwareVersions", []):
        for p in sv.get("personalities", []):
            if p.get("dmxModeRef") == mode:
                p["dmxModeRef"] = new_name  # keeps RDM personality -> mode link intact
    return out


def set_channel_name(ir: dict, mode: str, n: int, name: str) -> dict:
    out = copy.deepcopy(ir)
    ch = _chan(_mode(out, mode), n)
    name = (name or "").strip()
    if name:
        ch["name"] = name
    else:
        ch.pop("name", None)
    return out


def set_channel_attribute(ir: dict, mode: str, n: int, attribute: str) -> dict:
    attribute = (attribute or "").strip()
    if not ATTR_RE.match(attribute):
        raise EditError("EDIT-005", "attribute must start with a letter and contain only letters, digits, '_' or '.'")
    out = copy.deepcopy(ir)
    ch = _chan(_mode(out, mode), n)
    idx = fir.index(out)
    lcs = [idx["logical"][i] for i in ch.get("logicalChannelIds", []) if i in idx["logical"]]
    if not lcs:
        raise EditError("EDIT-005", "channel has no logical channel")
    old = lcs[0].get("attributeRef")
    lcs[0]["attributeRef"] = attribute
    for fid in lcs[0].get("functionIds", []):
        fn = idx["functions"].get(fid)
        if fn and fn.get("attributeRef") == old:
            fn["attributeRef"] = attribute
    return out


def set_channel_offsets(ir: dict, mode: str, n: int, offsets) -> dict:
    offs = _clean_offsets(offsets)
    out = copy.deepcopy(ir)
    m = _mode(out, mode)
    ch = _chan(m, n)
    ch["offset"] = offs
    ch["resolution"] = RES_OK[len(offs)]
    _recalc_footprint(m)
    return out


def add_channel(ir: dict, mode: str, offsets, attribute: str = "NoFeature", name: str = "") -> dict:
    offs = _clean_offsets(offsets)
    attribute = (attribute or "NoFeature").strip()
    if not ATTR_RE.match(attribute):
        raise EditError("EDIT-005", "invalid attribute name")
    out = copy.deepcopy(ir)
    m = _mode(out, mode)
    res = RES_OK[len(offs)]
    cid = _uid(out, f"{m['id']}-ch")
    lc_id, fn_id = f"{cid}-lc-1", f"{cid}-lc-1-fn-1"
    ch = {"id": cid, "resolution": res, "offset": offs, "dmxBreak": (m["channels"][0]["dmxBreak"] if m.get("channels") else "1"),
          "logicalChannelIds": [lc_id]}
    if m.get("geometryRef"):
        ch["geometryRef"] = m["geometryRef"]
    if name.strip():
        ch["name"] = name.strip()
    m.setdefault("channels", []).append(ch)
    out["runtimeModel"].setdefault("logicalChannels", []).append({"id": lc_id, "attributeRef": attribute, "functionIds": [fn_id]})
    out["runtimeModel"].setdefault("channelFunctions", []).append(
        {"id": fn_id, "name": name.strip() or attribute, "attributeRef": attribute, "dmxFrom": 0,
         "dmxTo": (1 << (8 * len(offs))) - 1, "resolution": res})
    _recalc_footprint(m)
    return out


def delete_channel(ir: dict, mode: str, n: int) -> dict:
    out = copy.deepcopy(ir)
    m = _mode(out, mode)
    ch = _chan(m, n)
    del m["channels"][n - 1]
    used = {i for mm in fir.iter_modes(out) for c in mm.get("channels", []) for i in c.get("logicalChannelIds", [])}
    rt = out["runtimeModel"]
    for lc_id in ch.get("logicalChannelIds", []):
        if lc_id in used:  # shared with another channel: keep
            continue
        lc = next((x for x in rt.get("logicalChannels", []) if x["id"] == lc_id), None)
        if lc:
            gone = set(lc.get("functionIds", []))
            fns = [f for f in rt.get("channelFunctions", []) if f["id"] in gone]
            set_ids = {sid for f in fns for sid in f.get("channelSetIds", [])}
            op_ids = {f.get("controlOperationId") for f in fns if f.get("controlOperationId")}
            rt["channelFunctions"] = [f for f in rt.get("channelFunctions", []) if f["id"] not in gone]
            rt["channelSets"] = [x for x in rt.get("channelSets", []) if x["id"] not in set_ids]
            rt["controlOperations"] = [o for o in rt.get("controlOperations", []) if o["id"] not in op_ids]
            rt["logicalChannels"] = [x for x in rt["logicalChannels"] if x["id"] != lc_id]
    _recalc_footprint(m)
    return out


def set_function_range(ir: dict, mode: str, n: int, function: str, dmx_from: int, dmx_to: int) -> dict:
    """The only operation that changes a DMX range - always explicit, never a side effect."""
    out = copy.deepcopy(ir)
    ch = _chan(_mode(out, mode), n)
    for _lc, fn in fir.channel_functions(out, ch):
        if fn["id"] == function or fn.get("name") == function:
            top = (1 << (8 * len(ch["offset"]))) - 1
            lo, hi = int(dmx_from), int(dmx_to)
            if not 0 <= lo <= hi <= top:
                raise EditError("EDIT-006", f"range must satisfy 0 <= from <= to <= {top}")
            fn["dmxFrom"], fn["dmxTo"] = lo, hi
            return out
    raise EditError("EDIT-006", f"function '{function}' not found on channel {n}")


def set_metadata(ir: dict, manufacturer: str, model: str) -> dict:
    if not manufacturer.strip() or not model.strip():
        raise EditError("EDIT-007", "manufacturer and model must not be empty")
    out = copy.deepcopy(ir)
    out["metadata"]["manufacturer"], out["metadata"]["model"] = manufacturer.strip(), model.strip()
    return out


def changes(old: dict, new: dict) -> list[str]:
    """Human-readable change list for the audit trail (structure-level, not a full diff)."""
    out: list[str] = []
    a, b = {m["id"]: m for m in fir.iter_modes(old)}, {m["id"]: m for m in fir.iter_modes(new)}
    for mid, mb in b.items():
        ma = a.get(mid)
        if not ma:
            out.append(f"mode+ {mb['name']}"); continue
        if ma["name"] != mb["name"]:
            out.append(f"mode {ma['name']} -> {mb['name']}")
        ca, cb = {c["id"]: c for c in ma["channels"]}, {c["id"]: c for c in mb["channels"]}
        for cid in cb.keys() - ca.keys():
            out.append(f"{mb['name']}: channel+ {cid}")
        for cid in ca.keys() - cb.keys():
            out.append(f"{mb['name']}: channel- {cid}")
        for cid in cb.keys() & ca.keys():
            if ca[cid].get("offset") != cb[cid].get("offset"):
                out.append(f"{mb['name']}: {cid} offset {ca[cid].get('offset')} -> {cb[cid].get('offset')}")
            if ca[cid].get("name") != cb[cid].get("name"):
                out.append(f"{mb['name']}: {cid} name {ca[cid].get('name')!r} -> {cb[cid].get('name')!r}")
    fa = {f["id"]: f for f in old["runtimeModel"].get("channelFunctions", [])}
    for f in new["runtimeModel"].get("channelFunctions", []):
        o = fa.get(f["id"])
        if o and (o.get("dmxFrom"), o.get("dmxTo")) != (f.get("dmxFrom"), f.get("dmxTo")):
            out.append(f"range {f['id']} {o.get('dmxFrom')}-{o.get('dmxTo')} -> {f.get('dmxFrom')}-{f.get('dmxTo')}")
        if o and o.get("attributeRef") != f.get("attributeRef"):
            out.append(f"attribute {f['id']} {o.get('attributeRef')} -> {f.get('attributeRef')}")
    if old["metadata"] != new["metadata"]:
        out.append("metadata changed")
    return out
