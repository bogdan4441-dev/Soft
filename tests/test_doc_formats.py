import zipfile

import pytest

from blumaforge.core import fixtureir as fir
from blumaforge.services import doc_formats as df, pdf_extract as px
from blumaforge.services.pdf_import import create_fixture_from_pdf_file

ROWS = [["Channel", "Function", "DMX value", "Description"], ["1", "Dimmer", "0-255", ""], ["2-3", "Pan", "0-65535", ""],
        ["4", "Shutter", "0-9", "Closed"], ["", "", "10-255", "Open"]]
ROWS_2MODES = ROWS + [["1", "Dimmer", "0-255", ""], ["2", "Red", "0-255", ""]]


def _csv(path, rows, sep=";"):
    path.write_text("\n".join(sep.join(r) for r in rows), encoding="utf-8-sig")
    return path


def _xlsx(path, rows):
    strings = sorted({c for r in rows for c in r if c})
    sx = "".join(f"<si><t>{s}</t></si>" for s in strings)
    body = ""
    for ri, r in enumerate(rows, 1):
        cells = "".join(f'<c r="{chr(65 + ci)}{ri}" t="s"><v>{strings.index(c)}</v></c>' for ci, c in enumerate(r) if c)
        body += f'<row r="{ri}">{cells}</row>'
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}>{sx}</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{body}</sheetData></worksheet>")
    return path


def _docx(path, rows):
    t = "".join("<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in r) + "</w:tr>" for r in rows)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                   f"<w:p><w:r><w:t>DMX chart</w:t></w:r></w:p><w:tbl>{t}</w:tbl></w:body></w:document>")
    return path


@pytest.mark.parametrize("make,name", [(lambda p: _csv(p, ROWS), "t.csv"), (lambda p: _csv(p, ROWS, ","), "t2.csv"),
                                       (lambda p: _csv(p, ROWS, "\t"), "t.tsv"), (lambda p: _xlsx(p, ROWS), "t.xlsx"),
                                       (lambda p: _docx(p, ROWS), "t.docx")])
def test_every_table_format_gives_same_channels(tmp_path, make, name):
    cands = px.extract(make(tmp_path / name))
    assert len(cands) == 1
    ch = cands[0].channels
    assert [c.offsets for c in ch] == [[1], [2, 3], [4]] and ch[1].name == "Pan" and len(ch[2].ranges) == 2
    assert cands[0].warnings[0].startswith("DOC-EXTRACT-001")


def test_two_modes_split_when_numbering_restarts(tmp_path):
    assert [len(c.channels) for c in px.extract(_csv(tmp_path / "m.csv", ROWS_2MODES))] == [3, 2]


def test_photos_are_refused_honestly(tmp_path):
    p = tmp_path / "scan.jpg"; p.write_bytes(b"\xff\xd8\xff")
    with pytest.raises(px.ExtractionError) as e:
        px.extract(p)
    assert e.value.code == "DOC-OCR-001" and df.kind(p) == "image"


def test_broken_and_empty_documents(tmp_path):
    bad = tmp_path / "b.xlsx"; bad.write_bytes(b"not a zip")
    with pytest.raises(px.ExtractionError) as e:
        px.extract(bad)
    assert e.value.code == "DOC-OPEN"
    empty = _csv(tmp_path / "e.csv", [["a", "b"], ["x", "y"]])
    with pytest.raises(px.ExtractionError) as e:
        px.extract(empty)
    assert e.value.code == "DOC-NO-CHANNELS"


def test_create_fixture_from_csv(tmp_path):
    from blumaforge.app import create_context
    ctx = create_context({"BLUMAFORGE_HOME": str(tmp_path / "h")})
    src = _csv(tmp_path / "t.csv", ROWS)
    cand = px.extract(src)[0]
    fid = create_fixture_from_pdf_file(ctx.registry, str(src), "Acme", "Table 1", [(cand.name, cand.channels)])
    ir = ctx.registry.document(fid)
    assert fir.schema_errors(ir) == [] and ir["provenance"]["sources"][0]["format"] == "DOCUMENT_CSV"
    assert ir["provenance"]["evidence"][0]["method"] == "heuristic-table"
    assert ctx.registry.manuals(fid) == []     # only PDFs are stored as manuals
    assert ctx.registry.rows()[0].state in ("VALIDATED", "ERROR", "DRAFT")
    ctx.db.close()
