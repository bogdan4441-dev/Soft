"""Honest adapter capability matrix (loaded from registries/conversion-adapter-registry.v1.json)."""
from __future__ import annotations

import json
from dataclasses import dataclass

from ..paths import resource_root

STATUSES = ("VERIFIED", "EXPERIMENTAL", "IMPORT_ONLY", "EXPORT_ONLY", "PLANNED", "RESEARCH_REQUIRED")
OPERATIONAL = {"VERIFIED", "EXPERIMENTAL", "IMPORT_ONLY", "EXPORT_ONLY"}


@dataclass(frozen=True)
class AdapterInfo:
    format: str
    label: str
    import_status: str
    export_status: str
    priority: str
    notes: str

    def can(self, direction: str) -> bool:
        s = self.import_status if direction == "import" else self.export_status
        if s == "IMPORT_ONLY":
            return direction == "import"
        if s == "EXPORT_ONLY":
            return direction == "export"
        return s in OPERATIONAL


def load() -> dict[str, AdapterInfo]:
    data = json.loads((resource_root() / "registries" / "conversion-adapter-registry.v1.json").read_text(encoding="utf-8"))
    return {a["format"]: AdapterInfo(a["format"], a.get("label", a["format"]), a["import"], a["export"], a.get("priority", ""), a.get("notes", ""))
            for a in data["adapters"]}
