"""Manual Version Diff + Fixture Impact Analysis (EXPERIMENTAL: built on the experimental PDF extraction).

Compares what two manual editions *say* (extracted drafts) and shows which parts of an existing FixtureIR
could be affected. It never modifies a FixtureIR: an approved document changes only through the editor's
controlled revision workflow."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..core import fixtureir as fir
from .pdf_extract import Candidate, ChannelDraft, extract, format_ranges

ADDED, REMOVED, CHANGED = "ADDED", "REMOVED", "CHANGED"
KINDS = ("MODE_ADDED", "MODE_REMOVED", "FOOTPRINT_CHANGED", "CHANNEL_ADDED", "CHANNEL_REMOVED", "CHANNEL_MOVED",
         "NAME_CHANGED", "RANGE_CHANGED", "RESOLUTION_CHANGED")


@dataclass
class Change:
    kind: str
    mode: str
    channel: str = ""       # offsets of the channel as written in the manual, e.g. "5" or "1-2"
    old: str = ""
    new: str = ""
    impact: list[str] = field(default_factory=list)   # affected FixtureIR objects, e.g. "Mover / ch 3"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "mode": self.mode, "channel": self.channel, "old": self.old, "new": self.new, "impact": self.impact}


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9а-яіїєґ]", "", (text or "").lower())


_COUNT = re.compile(r"[-–—:(,]?\s*\d+\s*(?:ch|chan\w*|кан\w*)\)?", re.I)


def mode_norm(name: str) -> str:
    """Mode headings often carry the channel count ('Mode 1 - 3 channels'); that must not make a new mode."""
    return norm(_COUNT.sub("", name or ""))


def _key(c: ChannelDraft) -> tuple:
    return tuple(c.offsets)


def _ranges(c: ChannelDraft) -> str:
    return format_ranges(c.ranges) if c.ranges else ""


def _pair_modes(old: list[Candidate], new: list[Candidate]) -> tuple[list[tuple[Candidate, Candidate]], list[Candidate], list[Candidate]]:
    """Pair modes by normalized name; if nothing matches by name but the counts are equal, pair by position."""
    by_old = {mode_norm(c.name): c for c in old}
    pairs, used = [], set()
    for n in new:
        o = by_old.get(mode_norm(n.name))
        if o is not None and id(o) not in used:
            pairs.append((o, n)); used.add(id(o))
    if not pairs and len(old) == len(new):
        return list(zip(old, new)), [], []
    paired_new = {id(n) for _, n in pairs}
    return pairs, [o for o in old if id(o) not in used], [n for n in new if id(n) not in paired_new]


def diff_candidates(old: list[Candidate], new: list[Candidate]) -> list[Change]:
    out: list[Change] = []
    pairs, removed, added = _pair_modes(old, new)
    for m in removed:
        out.append(Change("MODE_REMOVED", m.name, old=f"{m.footprint} ch"))
    for m in added:
        out.append(Change("MODE_ADDED", m.name, new=f"{m.footprint} ch"))
    for o, n in pairs:
        label = n.name or o.name
        if o.footprint != n.footprint:
            out.append(Change("FOOTPRINT_CHANGED", label, old=str(o.footprint), new=str(n.footprint)))
        pend_o, pend_n = list(o.channels), list(n.channels)
        pairs_ch: list[tuple[ChannelDraft, ChannelDraft]] = []
        for step in ("same", "name", "key"):   # most reliable evidence first
            for c in list(pend_o):
                twin = next((x for x in pend_n if (
                    (_key(x) == _key(c) and norm(x.name) == norm(c.name)) if step == "same" else
                    (norm(x.name) == norm(c.name) and norm(c.name)) if step == "name" else
                    _key(x) == _key(c))), None)
                if twin is not None:
                    pairs_ch.append((c, twin)); pend_o.remove(c); pend_n.remove(twin)
        for c in pend_o:
            out.append(Change("CHANNEL_REMOVED", label, c.spec, c.name))
        for c in pend_n:
            out.append(Change("CHANNEL_ADDED", label, c.spec, new=c.name))
        for a_, b_ in sorted(pairs_ch, key=lambda p: _key(p[0])):
            if _key(a_) != _key(b_) and a_.bits == b_.bits:
                out.append(Change("CHANNEL_MOVED", label, a_.spec, a_.spec, b_.spec))
            elif a_.bits != b_.bits:
                out.append(Change("RESOLUTION_CHANGED", label, a_.spec, f"{a_.bits}-bit", f"{b_.bits}-bit"))
            if norm(a_.name) != norm(b_.name):
                out.append(Change("NAME_CHANGED", label, a_.spec, a_.name, b_.name))
            if _ranges(a_) != _ranges(b_):
                out.append(Change("RANGE_CHANGED", label, a_.spec, _ranges(a_), _ranges(b_)))
    return out


def impact(changes: list[Change], ir: dict) -> list[Change]:
    """Fixture Impact Analysis: attach the FixtureIR modes/channels that a manual change may concern."""
    modes = list(fir.iter_modes(ir))
    names = {mode_norm(m["name"]): m for m in modes}
    for ch in changes:
        m = names.get(mode_norm(ch.mode)) or (modes[0] if len(modes) == 1 else None)
        if m is None:
            ch.impact = [f"? {ch.mode}"] if ch.kind.startswith("MODE") else []
            continue
        if ch.kind in ("MODE_ADDED", "MODE_REMOVED"):
            ch.impact = [m["name"]]
            continue
        if not ch.channel:
            ch.impact = [m["name"]]; continue
        want = [int(x) for x in re.findall(r"\d+", ch.channel)]
        offs = list(range(want[0], want[-1] + 1)) if len(want) > 1 else want
        hit = [i for i, c in enumerate(m.get("channels", []), 1) if set(c.get("offset", [])) & set(offs)]
        ch.impact = [f"{m['name']} / ch {i}" for i in hit] or [f"{m['name']} / —"]
    return changes


def diff_manuals(old_path: str | Path, new_path: str | Path, ir: dict | None = None, progress=None) -> list[Change]:
    changes = diff_candidates(extract(old_path, progress), extract(new_path, progress))
    return impact(changes, ir) if ir is not None else changes


def summary(changes: list[Change]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in changes:
        out[c.kind] = out.get(c.kind, 0) + 1
    return out
