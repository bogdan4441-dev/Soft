"""FixtureIR helpers. Everything here is a projection: nothing is cached or stored independently.
``modeCount`` is always derived from the canonical modes collection."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Iterator

from jsonschema import Draft202012Validator, FormatChecker

from ..paths import resource_root

SCHEMA_FILE = "fixtureir.v3.2-G.schema.json"
SCHEMA_VERSION = "3.2-G"


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    schema = json.loads((resource_root() / "schemas" / SCHEMA_FILE).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def schema_errors(ir: dict) -> list[str]:
    return [f"{'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
            for e in sorted(_validator().iter_errors(ir), key=lambda e: list(map(str, e.absolute_path)))]


def iter_modes(ir: dict) -> Iterator[dict]:
    for variant in ir.get("variants", []):
        yield from variant.get("modes", [])


def mode_count(ir: dict) -> int:
    return sum(1 for _ in iter_modes(ir))


def mode_names(ir: dict) -> list[str]:
    return [m.get("name", "") for m in iter_modes(ir)]


def footprints(ir: dict) -> list[int]:
    return [int(m.get("footprint", 0)) for m in iter_modes(ir)]


def index(ir: dict) -> dict:
    rt = ir.get("runtimeModel", {})
    return {
        "logical": {x["id"]: x for x in rt.get("logicalChannels", [])},
        "functions": {x["id"]: x for x in rt.get("channelFunctions", [])},
        "sets": {x["id"]: x for x in rt.get("channelSets", [])},
        "attributes": {x["name"]: x for x in ir.get("definitions", {}).get("attributes", [])},
    }


def channel_functions(ir: dict, channel: dict, idx: dict | None = None) -> list[tuple[dict, dict]]:
    idx = idx or index(ir)
    out = []
    for lc_id in channel.get("logicalChannelIds", []):
        lc = idx["logical"].get(lc_id)
        if not lc:
            continue
        for fid in lc.get("functionIds", []):
            fn = idx["functions"].get(fid)
            if fn:
                out.append((lc, fn))
    return out


def canonical_json(ir: dict) -> str:
    return json.dumps(ir, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def document_hash(ir: dict) -> str:
    return hashlib.sha256(canonical_json(ir).encode("utf-8")).hexdigest()


def fingerprint(ir: dict) -> str:
    """Derived semantic fingerprint (identity + structure), independent of generated ids."""
    idx = index(ir)
    modes = []
    for m in iter_modes(ir):
        chans = []
        for ch in m.get("channels", []):
            attrs = [lc["attributeRef"] for lc, _ in channel_functions(ir, ch, idx)]
            chans.append([ch.get("resolution"), ch.get("offset"), sorted(set(attrs))])
        modes.append([m.get("name"), m.get("footprint"), chans])
    md = ir.get("metadata", {})
    rdm = ir.get("protocols", {}).get("rdm", {})
    payload = {
        "manufacturer": (md.get("manufacturer") or "").strip().lower(),
        "model": (md.get("model") or "").strip().lower(),
        "modes": modes,
        "wheels": [[w.get("name"), len(w.get("slots", []))] for w in ir.get("physicalModel", {}).get("physicalWheels", [])],
        "geometry": [g.get("type") for g in ir.get("physicalModel", {}).get("geometries", [])],
        "rdm": [rdm.get("manufacturerId"), rdm.get("deviceModelId")],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
