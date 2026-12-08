"""Non-PDF source documents for fixture creation: CSV/TSV/TXT, XLSX, DOCX (stdlib only, no extra dependencies).
Photos/scans are NOT supported (needs OCR, which is not bundled): they are refused with DOC-OCR-001."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

TABLE_EXT = {".csv", ".tsv", ".txt", ".xlsx", ".docx", ".d4"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".heic"}
MAX_BYTES = 50 * 1024 * 1024
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def kind(path: str | Path) -> str:
    ext = Path(path).suffix.lower()
    return "pdf" if ext == ".pdf" else "table" if ext in TABLE_EXT else "image" if ext in IMAGE_EXT else "unknown"


def _text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _csv_rows(text: str) -> list[list[str]]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample else csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect)]


def _zip(path: Path) -> zipfile.ZipFile:
    z = zipfile.ZipFile(path)
    if sum(i.file_size for i in z.infolist()) > 400 * 1024 * 1024:   # zip-bomb guard
        raise ValueError("DOC-SIZE: archive expands to an unreasonable size")
    return z


def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xlsx_tables(path: Path) -> list[list[list[str]]]:
    with _zip(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_S + "si"):
                shared.append("".join(t.text or "" for t in si.iter(_S + "t")))
        sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        out = []
        for name in sheets:
            rows = []
            for r in ET.fromstring(z.read(name)).iter(_S + "row"):
                cells: dict[int, str] = {}
                for c in r.iter(_S + "c"):
                    v = c.find(_S + "v")
                    if c.get("t") == "inlineStr":
                        val = "".join(t.text or "" for t in c.iter(_S + "t"))
                    elif v is None or v.text is None:
                        continue
                    elif c.get("t") == "s":
                        val = shared[int(v.text)]
                    else:
                        val = v.text
                        if re.fullmatch(r"-?\d+\.0+", val):
                            val = val.split(".")[0]
                    cells[_col(c.get("r", "A1"))] = val
                if cells:
                    rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            out.append(rows)
        return out


def _docx(path: Path) -> tuple[list[list[list[str]]], list[str]]:
    with _zip(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    tables = []
    for tbl in root.iter(_W + "tbl"):
        rows = []
        for tr in tbl.iter(_W + "tr"):
            rows.append(["".join(t.text or "" for t in tc.iter(_W + "t")) for tc in tr.findall(_W + "tc")])
        tables.append(rows)
    paras = ["".join(t.text or "" for t in p.iter(_W + "t")) for p in root.iter(_W + "p")]
    return tables, [p for p in paras if p.strip()]


def read(path: str | Path) -> tuple[list[list[list[str]]], list[str]]:
    """Returns (tables, text_lines). Raises ValueError('CODE: ...') on unreadable input."""
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("DOC-SIZE: file is larger than 50 MB")
    ext = path.suffix.lower()
    try:
        if ext in (".csv", ".tsv"):
            return [_csv_rows(_text(path))], []
        if ext == ".txt":
            t = _text(path)
            return ([_csv_rows(t)] if ("\t" in t or ";" in t) else []), t.splitlines()
        if ext == ".xlsx":
            return _xlsx_tables(path), []
        if ext == ".docx":
            return _docx(path)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError(f"DOC-OPEN: cannot read {ext} file: {exc}") from exc
    raise ValueError(f"DOC-FORMAT: unsupported format {ext!r}")
