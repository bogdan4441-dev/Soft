"""JSON-catalog i18n. Ukrainian is the default; English is supported; a missing key falls back
UK -> EN -> the key itself, so a gap is visible rather than a crash."""
from __future__ import annotations

import json
from functools import lru_cache

from .paths import resource_root

LANGS = ("uk", "en")


@lru_cache(maxsize=None)
def catalog(lang: str) -> dict[str, str]:
    p = resource_root() / "resources" / "i18n" / f"{lang}.json"
    return json.loads(p.read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def validation_catalog() -> dict[str, str]:
    return json.loads((resource_root() / "resources" / "i18n" / "validation.uk.json").read_text(encoding="utf-8"))


class Translator:
    def __init__(self, lang: str = "uk"):
        self.lang = lang if lang in LANGS else "uk"

    def __call__(self, key: str, **kw) -> str:
        text = catalog(self.lang).get(key) or catalog("uk").get(key) or catalog("en").get(key) or key
        try:
            return text.format(**kw) if kw else text
        except (KeyError, IndexError):
            return text

    def issue(self, issue: dict) -> str:
        """Localized text for a validation issue (UA from catalog; EN from the engine)."""
        if self.lang == "uk":
            tpl = validation_catalog().get(issue["code"])
            if tpl:
                try:
                    return tpl.format(**issue.get("params", {}))
                except (KeyError, IndexError):
                    pass
        return issue.get("message", issue["code"])

    def license_text(self) -> str:
        return (resource_root() / "resources" / "licenses" / f"{self.lang}.txt").read_text(encoding="utf-8")
