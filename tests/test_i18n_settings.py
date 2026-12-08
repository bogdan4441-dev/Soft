import json
import sys

import pytest

from blumaforge import i18n
from blumaforge.i18n import Translator, catalog
from blumaforge.paths import AppPaths, resolve_paths, windows_documents_dir
from blumaforge.services.settings import Settings


def test_catalogs_have_identical_keys():
    assert set(catalog("uk")) == set(catalog("en"))


def test_no_empty_translations():
    for lang in ("uk", "en"):
        assert all(v.strip() for v in catalog(lang).values())


def test_placeholders_match_between_languages():
    import re
    f = lambda s: set(re.findall(r"{(\w+)}", s))
    for k in catalog("uk"):
        assert f(catalog("uk")[k]) == f(catalog("en")[k]), k


def test_fallback_to_key():
    assert Translator("uk")("no.such.key") == "no.such.key"


def test_license_text_exact():
    uk, en = Translator("uk").license_text(), Translator("en").license_text()
    assert "Тип ліцензії: Не визначено" in uk and "LightBohdan Ukraine" in uk
    assert "License type: Not specified" in en
    assert "MIT" not in uk + en and "GPL" not in uk + en  # license type must not be invented


def test_issue_localization():
    issue = {"code": "DMX-001", "message": "en", "params": {"mode": "M", "address": 3, "dmxBreak": "1"}}
    assert "M" in Translator("uk").issue(issue) and Translator("en").issue(issue) == "en"


def test_settings_defaults_and_sanitizing(tmp_path):
    p = tmp_path / "s.json"
    s = Settings(p)
    assert (s["language"], s["theme"], s["mode"], s["density"]) == ("uk", "dark", "standard", "comfortable")
    p.write_text(json.dumps({"language": "xx", "theme": "light", "evil": 1}), encoding="utf-8")
    s = Settings(p)
    assert s["language"] == "uk" and s["theme"] == "light" and "evil" not in s.data
    s.set(mode="engineering", density="compact", theme="bogus")
    s2 = Settings(p)
    assert s2["mode"] == "engineering" and s2["density"] == "compact" and s2["theme"] == "light"


def test_corrupt_settings_file_falls_back(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{not json", encoding="utf-8")
    assert Settings(p)["language"] == "uk"


def test_home_override_layout(tmp_path):
    paths = resolve_paths({"BLUMAFORGE_HOME": str(tmp_path)}).ensure()
    assert paths.db_file.parent.is_dir() and (paths.documents / "Fixtures").is_dir() and paths.backups.is_dir()


@pytest.mark.skipif(sys.platform != "win32", reason="Known Folder API exists only on Windows")
def test_windows_documents_known_folder():
    d = windows_documents_dir()
    assert d.is_dir()


def test_selftest_pdf_builder_is_a_valid_pdf(tmp_path):
    pytest.importorskip("pdfplumber")
    from blumaforge.selftest import _tiny_pdf
    from blumaforge.services.pdf_extract import extract
    f = tmp_path / "t.pdf"; f.write_bytes(_tiny_pdf())
    assert [c.name for c in extract(f)[0].channels] == ["Dimmer", "Zoom"]
