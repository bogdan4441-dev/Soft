from __future__ import annotations

import json
from pathlib import Path

DEFAULTS = {"language": "uk", "theme": "dark", "density": "comfortable", "mode": "standard", "contrast": "standard", "gdtf_share_user": ""}
CHOICES = {"language": ("uk", "en"), "theme": ("dark", "light", "system"), "density": ("comfortable", "compact", "dense"),
           "mode": ("standard", "engineering"), "contrast": ("standard", "high"), "gdtf_share_user": None}  # None = free text (never a password)


class Settings:
    """JSON settings under %APPDATA%/B-LumaForge/settings.json (not the registry); values are sanitized on load."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = dict(DEFAULTS)
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            for k, v in loaded.items():
                if k in DEFAULTS and self._valid(k, v):
                    self.data[k] = v
        except (OSError, ValueError, AttributeError):
            pass

    @staticmethod
    def _valid(k, v) -> bool:
        return (isinstance(v, str) and len(v) <= 100) if CHOICES[k] is None else v in CHOICES[k]

    def __getitem__(self, k):
        return self.data[k]

    def set(self, **kw) -> None:
        for k, v in kw.items():
            if k in DEFAULTS and self._valid(k, v):
                self.data[k] = v
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)  # atomic
