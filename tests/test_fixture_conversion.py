import json
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1] / "schemas"
SCHEMA = json.loads((ROOT / "fixture-conversion.v1.schema.json").read_text())


def validate(instance):
    v = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    return list(v.iter_errors(instance))


def base():
    return {
      "conversionId":"conv-test-001",
      "source":{"format":"GRANDMA3_XML","fileName":"fixture.xml"},
      "target":{"format":"GDTF","fileName":"fixture.gdtf"},
      "fixtureIrVersion":"3.2-G",
      "status":"COMPLETED_WITH_WARNINGS",
      "compatibility":{"score":0.94,"features":[{"path":"physicalModel.geometry","status":"DEGRADED","reason":"Target mapping requires review"}]},
      "mappings":[{"mappingId":"map-001","sourcePath":"attributes.Pan","targetPath":"attributes.Pan","decision":"CANONICAL","status":"FULL"}],
      "issues":[{"code":"CONV-UNSUPPORTED-001","severity":"MEDIUM","path":"physicalModel.geometry","message":"Target representation requires review"}],
      "roundtrip":{"status":"WARNING","semanticFidelity":0.94,"differences":1},
      "audit":[]
    }


def test_valid_session():
    assert validate(base()) == []


def test_score_bounds():
    x=base(); x["compatibility"]["score"]=1.1
    assert validate(x)


def test_unknown_format_rejected():
    x=base(); x["target"]["format"]="UNKNOWN"
    assert validate(x)


def test_issue_code_namespace():
    x=base(); x["issues"][0]["code"]="DMX-001"
    assert validate(x)


def test_roundtrip_fidelity_bounds():
    x=base(); x["roundtrip"]["semanticFidelity"]=-0.1
    assert validate(x)
