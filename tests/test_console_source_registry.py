import json
import re
from pathlib import Path
from urllib.parse import urlparse

REGISTRY_PATH = Path(__file__).resolve().parents[1] / "registries" / "console-source-registry.v1.json"


def load_registry():
    with REGISTRY_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def test_json_loads_and_core_shape():
    r = load_registry()
    assert r["$schemaVersion"] == "1.0"
    assert r["registryId"] == "blumaforge-console-source-registry"
    assert isinstance(r["sources"], list) and r["sources"]
    assert isinstance(r["trustPolicy"], dict)
    assert isinstance(r["adapterPolicy"], dict)
    assert isinstance(r["ragPolicy"], dict)


def test_unique_source_ids():
    ids = [s["sourceId"] for s in load_registry()["sources"]]
    assert len(ids) == len(set(ids)), "sourceId values must be unique"


def test_required_source_fields():
    required = {"sourceId", "vendor", "platform", "title", "sourceType", "topic", "url", "trustTier", "ragCollections"}
    for source in load_registry()["sources"]:
        missing = required - source.keys()
        assert not missing, f'{source.get("sourceId")}: missing {sorted(missing)}'
        assert all(isinstance(source[k], str) and source[k].strip() for k in required - {"ragCollections"})
        assert isinstance(source["ragCollections"], list) and source["ragCollections"]


def test_source_urls_are_https():
    for s in load_registry()["sources"]:
        u = urlparse(s["url"])
        assert u.scheme == "https", f'{s["sourceId"]}: URL must use HTTPS'
        assert u.netloc, f'{s["sourceId"]}: URL must have host'


def test_trust_tiers_exist_and_scores_are_normalized():
    r = load_registry()
    policy = r["trustPolicy"]
    for name, score in policy.items():
        assert isinstance(score, (int, float)) and not isinstance(score, bool)
        assert 0 <= score <= 1, f"{name}: trust score out of range"
    for s in r["sources"]:
        assert s["trustTier"] in policy, f'{s["sourceId"]}: unknown trust tier'


def test_artifact_format_fields():
    for source in load_registry()["sources"]:
        for artifact in source.get("supportedArtifacts", []):
            assert isinstance(artifact.get("kind"), str) and artifact["kind"]
            assert isinstance(artifact.get("format"), str) and artifact["format"]
            ext = artifact.get("extension")
            if ext is not None:
                assert re.fullmatch(r"\.[A-Za-z0-9]+", ext), f'{source["sourceId"]}: invalid extension {ext}'
            else:
                has_filename = isinstance(artifact.get("fileName"), str) and bool(artifact.get("fileName"))
                requires_detection = artifact.get("extensionVerification") == "REQUIRED"
                assert has_filename or requires_detection, (
                    f'{source["sourceId"]}: artifact without extension needs fileName or extensionVerification=REQUIRED'
                )

def test_ambiguous_extensions_are_not_extension_only():
    r = load_registry()
    ap = r["adapterPolicy"]
    assert ap["extensionOnlyDetectionAllowed"] is False
    assert ap["requireContentSignatureForAmbiguousFormats"] is True
    ambiguous = set(ap["ambiguousExtensions"])
    assert {".xml", ".csv", ".zip"}.issubset(ambiguous)
    required_detectors = {"MIME_TYPE", "FILE_SIGNATURE", "STRUCTURE_SIGNATURE"}
    assert required_detectors.issubset(set(ap["detectors"]))
    assert ap["unknownFormatAction"] == "QUARANTINE"


def test_format_collisions_require_content_detection():
    r = load_registry()
    ext_to_formats = {}
    for s in r["sources"]:
        for a in s.get("supportedArtifacts", []):
            ext = a.get("extension")
            if ext:
                ext_to_formats.setdefault(ext, set()).add(a["format"])
    ambiguous = set(r["adapterPolicy"]["ambiguousExtensions"])
    for ext, formats in ext_to_formats.items():
        if len(formats) > 1:
            assert ext in ambiguous, f"{ext} maps to multiple formats {formats} but is not marked ambiguous"


def test_rag_policy_safety_guards():
    p = load_registry()["ragPolicy"]
    assert p["preferAuthoritativeSources"] is True
    assert p["communityClaimsRequireIndependentVerification"] is True
    assert p["consoleExpertMustPreferMatchingPlatformSources"] is True


def test_forbidden_unverified_extensions_absent():
    # Regression guard: we intentionally did not invent extensions for these formats.
    for s in load_registry()["sources"]:
        for a in s.get("supportedArtifacts", []):
            if a["format"] in {"HOG_LIBRARY_ARCHIVE", "ONYX_FIXTURE_LIBRARY"}:
                assert a.get("extension") is None
                assert a.get("extensionVerification") == "REQUIRED"


def test_known_contract_examples():
    sources = {s["sourceId"]: s for s in load_registry()["sources"]}
    ma3 = sources["ma3-fixture-export"]["supportedArtifacts"]
    assert any(a["format"] == "GRANDMA3_XML" and a["extension"] == ".xml" for a in ma3)
    assert any(a["format"] == "GDTF" and a["extension"] == ".gdtf" for a in ma3)
    avo = sources["avolites-personality-library"]["supportedArtifacts"]
    assert any(a["format"] == "AVOLITES_D4" and a["extension"] == ".d4" for a in avo)
    cham = sources["chamsys-fixture-files"]["supportedArtifacts"]
    assert any(a["format"] == "CHAMSYS_HEAD" and a["extension"] == ".hed" for a in cham)
    assert any(a["format"] == "CHAMSYS_HEAD_LIBRARY" and a.get("fileName") == "heads.all" for a in cham)


def test_no_duplicate_artifacts_within_source():
    for s in load_registry()["sources"]:
        keys=[]
        for a in s.get("supportedArtifacts", []):
            key=(a.get("kind"),a.get("format"),a.get("extension"),a.get("fileName"))
            keys.append(key)
        assert len(keys)==len(set(keys)), f'{s["sourceId"]}: duplicate artifact declarations'
