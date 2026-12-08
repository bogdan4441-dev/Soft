"""Validation engine. Every issue carries a stable ``code`` + ``params``; human text comes from the i18n
catalog (``validation.<lang>.json``) with the English text below as fallback. ``mode``/``channel``
(1-based) let the UI navigate to the affected object."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict

from ..core import fixtureir as fir

ERROR, WARNING, INFO = "ERROR", "WARNING", "INFO"
DMX_MAX = 512

MESSAGES = {
    "STRUCT-001": "The fixture has no DMX modes.",
    "STRUCT-002": "Mode '{mode}' has no channels.",
    "META-001": "Manufacturer or model name is missing.",
    "DMX-001": "Mode '{mode}': DMX address {address} is used by more than one channel (break {dmxBreak}).",
    "DMX-002": "Mode '{mode}': declared footprint {footprint} differs from highest used address {used}.",
    "DMX-003": "Mode '{mode}': address {address} is not used by any channel (gap).",
    "DMX-004": "Mode '{mode}', channel {channel}: resolution {resolution} does not match {count} offset(s).",
    "DMX-005": "Mode '{mode}', channel {channel}: function '{function}' does not cover the full range (gap {gapFrom}-{gapTo}).",
    "DMX-006": "Mode '{mode}', channel {channel}: function '{function}' has an invalid DMX range {dmxFrom}-{dmxTo} (max {max}).",
    "DMX-007": "Mode '{mode}', channel {channel}: offset {offset} is outside 1-512.",
    "DMX-008": "Mode '{mode}', channel {channel}: function ranges overlap at '{function}'.",
    "REF-001": "Attribute '{attribute}' is not defined in the fixture's attribute definitions.",
    "REF-002": "Mode '{mode}' refers to unknown geometry '{geometry}'.",
    "REF-003": "Function '{function}' refers to unknown wheel '{wheel}'.",
    "REF-004": "Mode '{mode}', channel {channel}: unknown geometry '{geometry}'.",
    "RDM-001": "RDM personality {personality} points to unknown DMX mode '{mode}'.",
    "RDM-002": "RDM {field} {value} is outside the 16-bit range.",
    "RDM-003": "RDM personality value {personality} is used more than once.",
    "RDM-004": "Mode '{mode}' has no RDM personality.",
    "IMPORT-001": "Import warning: {message}",
    "SCHEMA-001": "FixtureIR schema violation: {message}",
}


@dataclass
class Issue:
    code: str
    severity: str
    params: dict = field(default_factory=dict)
    mode: str | None = None
    channel: int | None = None

    @property
    def message(self) -> str:
        try:
            return MESSAGES[self.code].format(**self.params)
        except (KeyError, IndexError):
            return MESSAGES.get(self.code, self.code)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["message"] = self.message
        return d


def _res_max(resolution: str) -> int:
    n = resolution.split("_")[-1]
    return (1 << int(n)) - 1 if n.isdigit() else 255


def validate(ir: dict) -> dict:
    """Return {status, summary, issues[]}. Never mutates ``ir``."""
    issues: list[Issue] = []

    def add(*a, **k):
        issues.append(Issue(*a, **k))

    for msg in fir.schema_errors(ir):
        add("SCHEMA-001", ERROR, {"message": msg})
    md = ir.get("metadata", {})
    if not (md.get("manufacturer") or "").strip() or not (md.get("model") or "").strip():
        add("META-001", WARNING)

    modes = list(fir.iter_modes(ir))
    if not modes:
        add("STRUCT-001", ERROR)
    idx = fir.index(ir)
    attr_names = set(idx["attributes"])
    geo_names = {g.get("name") for g in ir.get("physicalModel", {}).get("geometries", [])}
    wheel_names = {w.get("name") for w in ir.get("physicalModel", {}).get("physicalWheels", [])}

    for w in ir.get("conversion", {}).get("warnings", []):
        add("IMPORT-001", INFO, {"message": w.get("message", ""), "path": w.get("path")})

    seen_attr: set[str] = set()
    for mode in modes:
        mname = mode.get("name", "")
        chans = mode.get("channels", [])
        if not chans:
            add("STRUCT-002", WARNING, {"mode": mname}, mode=mname)
        if mode.get("geometryRef") and geo_names and mode["geometryRef"] not in geo_names:
            add("REF-002", ERROR, {"mode": mname, "geometry": mode["geometryRef"]}, mode=mname)
        used: dict[tuple, int] = {}
        for n, ch in enumerate(chans, 1):
            offsets = ch.get("offset", [])
            res = ch.get("resolution", "BIT_8")
            if res != "VIRTUAL" and res != f"BIT_{len(offsets) * 8}":
                add("DMX-004", ERROR, {"mode": mname, "channel": n, "resolution": res, "count": len(offsets)}, mode=mname, channel=n)
            for off in offsets:
                if not 1 <= off <= DMX_MAX:
                    add("DMX-007", ERROR, {"mode": mname, "channel": n, "offset": off}, mode=mname, channel=n)
                key = (str(ch.get("dmxBreak", "1")), off)
                if key in used:
                    add("DMX-001", ERROR, {"mode": mname, "address": off, "dmxBreak": key[0]}, mode=mname, channel=n)
                used[key] = n
            if ch.get("geometryRef") and geo_names and ch["geometryRef"] not in geo_names:
                add("REF-004", ERROR, {"mode": mname, "channel": n, "geometry": ch["geometryRef"]}, mode=mname, channel=n)
            for lc in (idx["logical"].get(i) for i in ch.get("logicalChannelIds", [])):
                if lc and lc.get("attributeRef") not in (None, "NoFeature") and lc["attributeRef"] not in attr_names:
                    if lc["attributeRef"] not in seen_attr:
                        seen_attr.add(lc["attributeRef"])
                        add("REF-001", WARNING, {"attribute": lc["attributeRef"]}, mode=mname, channel=n)
            _check_functions(idx, ch, mname, n, res, wheel_names, add)
        if used:
            for brk in {k[0] for k in used}:
                top = max(a for b, a in used if b == brk)
                for a in range(1, top):
                    if (brk, a) not in used:
                        add("DMX-003", INFO, {"mode": mname, "address": a, "dmxBreak": brk}, mode=mname)
            top_all = max(a for _, a in used)
            if int(mode.get("footprint", 0)) != top_all:
                add("DMX-002", WARNING, {"mode": mname, "footprint": mode.get("footprint"), "used": top_all}, mode=mname)

    _check_rdm(modes, ir, add)
    counts = {s: sum(1 for i in issues if i.severity == s) for s in (ERROR, WARNING, INFO)}
    status = "ERROR" if counts[ERROR] else "WARNING" if counts[WARNING] else "PASS"
    return {"status": status, "summary": counts, "issues": [i.to_dict() for i in issues]}


def _check_functions(idx, ch, mname, n, res, wheel_names, add):
    top = _res_max(res)
    for lc_id in ch.get("logicalChannelIds", []):
        lc = idx["logical"].get(lc_id)
        if not lc:
            continue
        fns = [idx["functions"][f] for f in lc.get("functionIds", []) if f in idx["functions"]]
        prev_end = -1
        for fn in fns:
            fname = fn.get("name", "")
            lo, hi = fn.get("dmxFrom", 0), fn.get("dmxTo", 0)
            if lo > hi or hi > top:
                add("DMX-006", ERROR, {"mode": mname, "channel": n, "function": fname, "dmxFrom": lo, "dmxTo": hi, "max": top}, mode=mname, channel=n)
            if lo <= prev_end:
                add("DMX-008", ERROR, {"mode": mname, "channel": n, "function": fname}, mode=mname, channel=n)
            elif lo > prev_end + 1:
                add("DMX-005", WARNING, {"mode": mname, "channel": n, "function": fname, "gapFrom": prev_end + 1, "gapTo": lo - 1}, mode=mname, channel=n)
            prev_end = max(prev_end, hi)
            if fn.get("wheelRef") and wheel_names and fn["wheelRef"] not in wheel_names:
                add("REF-003", ERROR, {"function": fname, "wheel": fn["wheelRef"]}, mode=mname, channel=n)
        if fns and prev_end < top:
            add("DMX-005", WARNING, {"mode": mname, "channel": n, "function": fns[-1].get("name", ""), "gapFrom": prev_end + 1, "gapTo": top}, mode=mname, channel=n)


def _check_rdm(modes, ir, add):
    rdm = ir.get("protocols", {}).get("rdm")
    if not rdm:
        return
    names = {m.get("name") for m in modes}
    for f in ("manufacturerId", "deviceModelId"):
        v = rdm.get(f)
        if v is not None and not 0 <= v <= 0xFFFF:
            add("RDM-002", ERROR, {"field": f, "value": v})
    seen, linked = set(), set()
    for sv in rdm.get("softwareVersions", []):
        for p in sv.get("personalities", []):
            if p.get("dmxModeRef") not in names:
                add("RDM-001", ERROR, {"personality": p.get("value"), "mode": p.get("dmxModeRef")})
            else:
                linked.add(p["dmxModeRef"])
            if p.get("value") in seen:
                add("RDM-003", ERROR, {"personality": p.get("value")})
            seen.add(p.get("value"))
    for m in sorted(names - linked):
        add("RDM-004", INFO, {"mode": m}, mode=m)
