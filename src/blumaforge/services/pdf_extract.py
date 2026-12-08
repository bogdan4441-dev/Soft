"""EXPERIMENTAL: heuristic extraction of DMX channel tables from fixture-manual PDFs.

Nothing here is authoritative. The output is a *draft* the person must review; it never reaches the registry
without explicit confirmation and is always marked as extracted from a PDF (PDF-EXTRACT-001). Scanned PDFs
(no text layer) are refused: OCR is not supported."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

DASH = r"[-–—~…]|\bto\b"
_SPEC_SEP = re.compile(r"\s*[-–—/+&,]\s*")
_FINE = re.compile(r"\b(fine|lsb|16[- ]?bit|точн\w*|тонк\w*)\b", re.I)
_HEADING = re.compile(r"(\d{1,3})\s*(?:ch\b|channels?\b|chan\b|канал\w*|кан\b)|\bchannels?\s+\d{1,3}\s+mode\b|\bmode\b\s*[\w-]+|\bрежим\b\s*[\w-]+", re.I)
_KEYWORDS = re.compile(r"dmx|channel|канал|\bch\b", re.I)

COL_CHANNEL = re.compile(r"^(ch|chan|channel|channels|dmx|addr|address|канал|канали|кан)\b", re.I)
COL_VALUE = re.compile(r"(value|range|dmx\s*value|values|значення|діапазон|значен)", re.I)
COL_NAME = re.compile(r"(function|name|description|feature|parameter|функція|опис|назва|параметр)", re.I)

# GDTF attribute guesses, matched with word boundaries on the lower-cased channel name. First match wins.
ATTRIBUTE_RULES: list[tuple[str, str]] = [
    (r"\b(color|colour)\s*(wheel|1)\b", "Color1"), (r"\bgobo\s*(rot|rotation|spin)", "Gobo1Pos"), (r"\bgobo\b", "Gobo1"),
    (r"\b(master\s*)?(dimmer|intensity|dim)\b|\bmaster\b", "Dimmer"), (r"\bpan\b", "Pan"), (r"\btilt\b", "Tilt"),
    (r"\b(shutter|strobe)\b", "Shutter1"), (r"\bzoom\b", "Zoom"), (r"\bfocus\b", "Focus1"), (r"\biris\b", "Iris"),
    (r"\bprism\b", "Prism1"), (r"\bfrost\b", "Frost1"), (r"\b(red|r)\b", "ColorAdd_R"), (r"\b(green|g)\b", "ColorAdd_G"),
    (r"\b(blue|b)\b", "ColorAdd_B"), (r"\b(white|w)\b", "ColorAdd_W"), (r"\bamber\b", "ColorAdd_A"), (r"\b(uv|ultraviolet)\b", "ColorAdd_UV"),
    (r"\bcyan\b", "ColorSub_C"), (r"\bmagenta\b", "ColorSub_M"), (r"\byellow\b", "ColorSub_Y"), (r"\bcto\b", "CTO"),
]


@dataclass
class Range:
    lo: int
    hi: int
    label: str = ""


@dataclass
class ChannelDraft:
    offsets: list[int]
    name: str
    attribute: str = ""
    ranges: list[Range] = field(default_factory=list)
    page: int | None = None
    notes: list[str] = field(default_factory=list)
    heading: str = ""

    @property
    def bits(self) -> int:
        return 8 * len(self.offsets)

    @property
    def spec(self) -> str:
        return "-".join(map(str, (self.offsets[0], self.offsets[-1]))) if len(self.offsets) > 1 else str(self.offsets[0])


@dataclass
class Candidate:
    name: str
    channels: list[ChannelDraft] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ai: bool = False        # proposed by an AI model: confidence is capped, never CONFIRMED

    @property
    def footprint(self) -> int:
        return max((o for c in self.channels for o in c.offsets), default=0)

    @property
    def menu_like(self) -> bool:
        """Settings/menu table: channel 'names' are display codes such as A001, U255, CL01 (not function names)."""
        if len(self.channels) < 3:
            return False
        code = sum(1 for c in self.channels if re.fullmatch(r"[A-Za-z]{1,2}\s?\d{1,3}|[A-Za-z]{1,2}", c.name.strip()))
        return code / len(self.channels) >= 0.45

    @property
    def confidence(self) -> str:
        """LOW / MEDIUM / HIGH from simple consistency signals (never a guarantee of correctness)."""
        if not self.channels:
            return "LOW"
        if self.ai:
            return "LOW" if len(self.channels) < 2 else "MEDIUM"
        if self.menu_like or len(self.channels) < 3:
            return "LOW"
        offs = sorted(o for c in self.channels for o in c.offsets)
        continuous = offs == list(range(1, len(offs) + 1))
        named = sum(1 for c in self.channels if len(c.name) >= 2) / len(self.channels)
        covered = sum(1 for c in self.channels if _covers(c)) / len(self.channels)
        nearly = bool(offs) and offs[0] == 1 and len(set(offs)) == len(offs) and (offs[-1] - len(offs)) <= max(1, len(offs) // 8)
        score = (continuous * 2 + (1 if nearly and not continuous else 0)) + (named > 0.9) + (covered > 0.5) + (len(self.channels) >= 3)
        return "HIGH" if score >= 5 else "MEDIUM" if score >= 3 else "LOW"


class ExtractionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ---------- parsing primitives ----------
_HOMOGLYPH = str.maketrans("АВЕКМНОРСТХаеорсухі", "ABEKMHOPCTXaeopcyxi")


def _fix_token(tok: str) -> str:
    """Cyrillic look-alikes inside Latin/number tokens (bad PDF fonts: 'СН', 'Ве', 'Маcro') become Latin."""
    if not re.search(r"[\u0400-\u04FF]", tok):
        return tok
    if re.search(r"[A-Za-z0-9]", tok) or tok.upper() in ("СН", "ВЕ"):
        return tok.translate(_HOMOGLYPH)
    return tok


def clean(text: str | None) -> str:
    t = re.sub(r"\s+", " ", (text or "").replace("\u00a0", " ")).strip()
    return " ".join(_fix_token(w) for w in t.split(" ")) if t else t


def parse_channel_spec(text: str) -> list[int] | None:
    """'1' -> [1]; '1-2', '1/2', '1+2', '1 & 2', 'CH 3', '01' -> offsets. 2..4 consecutive channels = 16..32 bit."""
    t = clean(text)
    t = re.sub(r"^(?:ch(?:an(?:nel)?)?|канал|кан)\.?\s*", "", t, flags=re.I)
    if not re.fullmatch(r"\d{1,3}(?:\s*[-–—/+&,]\s*\d{1,3})*", t):
        return None
    nums = [int(x) for x in re.findall(r"\d{1,3}", t)]
    if len(nums) == 1:
        return nums if 1 <= nums[0] <= 512 else None
    if len(nums) == 2 and nums[1] > nums[0]:
        span = list(range(nums[0], nums[1] + 1))
    else:
        span = nums
    if not (2 <= len(span) <= 4) or span != list(range(span[0], span[0] + len(span))) or span[0] < 1 or span[-1] > 512:
        return None
    return span


def parse_range(text: str) -> tuple[int, int] | None:
    """'0-255', '0 ~ 9', '000–009', '12 to 20', '255' -> (lo, hi). Percentages and decimals are not accepted."""
    t = clean(text)
    t = re.sub(r"(?<!\d)(0{1,2})\s(\d{1,2})(?=\s*(?:-|–|—|~))", r"\1\2", t)   # PDF cell artefact: "00 5 -255" -> "005-255"
    m = re.fullmatch(rf"(\d{{1,5}})\s*(?:{DASH})\s*(\d{{1,5}})", t, flags=re.I)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        return (lo, hi) if lo <= hi else None
    if re.fullmatch(r"\d{1,5}", t):
        return int(t), int(t)
    return None


def format_ranges(ranges: list[Range]) -> str:
    return "; ".join(f"{r.lo}-{r.hi}" + (f":{r.label}" if r.label else "") for r in ranges)


def parse_ranges_text(text: str) -> list[Range]:
    """Inverse of format_ranges (used by the review table). Raises ValueError on bad input."""
    out = []
    for part in filter(None, (p.strip() for p in text.split(";"))):
        spec, _, label = part.partition(":")
        r = parse_range(spec)
        if r is None:
            raise ValueError(part)
        out.append(Range(r[0], r[1], label.strip()))
    return out


def guess_attribute(name: str) -> tuple[str, bool]:
    """Return (GDTF attribute, guessed_from_known_rules). Unknown names become a sanitized custom attribute."""
    low = _FINE.sub(" ", name.lower())
    for pattern, attr in ATTRIBUTE_RULES:
        if re.search(pattern, low):
            return attr, True
    words = re.findall(r"[A-Za-z0-9]+", name)
    custom = "".join(w.capitalize() for w in words[:4]) or "Custom"
    return (custom if not custom[0].isdigit() else "Ch" + custom), False


def _covers(c: ChannelDraft) -> bool:
    return bool(c.ranges) and c.ranges[0].lo == 0 and c.ranges[-1].hi >= 255


# ---------- table / text interpretation ----------
def _columns(header: list[str]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for i, h in enumerate(header):
        h = clean(h)
        if "channel" not in cols and COL_CHANNEL.search(h):
            cols["channel"] = i
        elif "value" not in cols and COL_VALUE.search(h):
            cols["value"] = i
        elif "name" not in cols and COL_NAME.search(h):
            cols["name"] = i
    return cols


def label_extra(r: list[str], cols: dict[str, int]) -> str:
    return " ".join(c for i, c in enumerate(r) if i not in (cols.get("channel"), cols.get("value"), cols.get("name")) and c)


_MODE_COL = re.compile(r"^(\d{1,3})\s?CH\b(?:\s*mode)?$", re.I)
_RANGE_IN_TEXT = re.compile(rf"(\d{{1,3}})\s*(?:{DASH})\s*(\d{{1,3}})((?:(?!\b\d{{1,3}}\s*(?:{DASH})\s*\d).)*)", re.I)


def matrix_to_channels(rows: list[list[str | None]], page: int | None = None) -> list[ChannelDraft]:
    """Cross-mode matrix: first column 'CH1', 'CH2'..., one column per mode ('2CH mode', '6CH mode'...), cells '0-255 text'."""
    rows = [[clean(c) for c in r] for r in rows if r and any(clean(c) for c in r)]
    if len(rows) < 2:
        return []
    modes = {i: c for i, c in enumerate(rows[0]) if i > 0 and _MODE_COL.match(c)}
    if len(modes) < 2:
        return []
    per_mode: dict[int, list[ChannelDraft]] = {i: [] for i in modes}
    cur_n = None
    for r in rows[1:]:
        m = re.fullmatch(r"(?:ch\s*)?(\d{1,3})", r[0], flags=re.I) if r and r[0] else None
        if m:
            cur_n = int(m.group(1))
        if cur_n is None:
            continue
        for i, label in modes.items():
            text = r[i] if i < len(r) else ""
            if not text:
                continue
            chs = per_mode[i]
            if m or not chs or chs[-1].offsets != [cur_n]:
                chs.append(ChannelDraft([cur_n], "", page=page, heading=label))
            ch = chs[-1]
            found = list(_RANGE_IN_TEXT.finditer(text))
            for f in found:
                ch.ranges.append(Range(int(f.group(1)), int(f.group(2)), clean(f.group(3))))
            if not ch.name:
                ch.name = (found[0].group(3) if found else text).strip() or text
    return [c for i in modes for c in per_mode[i]]


_HDR_MODE = re.compile(r"^(\d{1,3})\s?CH$", re.I)


def matrix_from_words(pdf_pages) -> tuple[list[ChannelDraft], set[int]]:
    """Layout-aware cross-mode matrix reader (words + x positions), robust to cells spanning many lines and pages.
    Header line: several tokens like '2CH' '6CH' '8CH'; row labels 'CH1' 'CH2'...; the column of a word is decided by its x position.
    Returns (channel drafts, page numbers consumed)."""
    cols: list[tuple[float, str]] = []
    blocks: dict[tuple[str, int], dict] = {}
    order: list[tuple[str, int]] = []
    used: set[int] = set()
    cur_n: int | None = None
    for pno, page in enumerate(pdf_pages, 1):
        try:
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
        except Exception:
            continue
        lines: dict[int, list] = {}
        for w in words:
            lines.setdefault(round(w["top"] / 3), []).append(w)
        hdr = [ws for ws in (sorted(v, key=lambda w: w["x0"]) for v in lines.values()) if sum(bool(_HDR_MODE.match(w["text"])) for w in ws) >= 2]
        if hdr:
            cols = [(w["x0"], w["text"].upper()) for w in hdr[0] if _HDR_MODE.match(w["text"])]
            hdr_top = min(w["top"] for w in hdr[0])
            cur_n = None
        else:
            hdr_top = -1
        if not cols:
            continue
        first_x = cols[0][0]
        labels = sorted(((w["top"], int(w["text"][2:])) for w in words
                         if re.fullmatch(r"CH\d{1,3}", w["text"], flags=re.I) and w["x0"] < first_x - 8 and w["top"] > hdr_top), key=lambda t: t[0])
        body = sorted((w for w in words if "://" not in w["text"] and w["top"] > 40), key=lambda w: (round(w["top"] / 3), w["x0"]))
        starts_in_cols = bool(body) and body[0]["x0"] >= first_x - 8 and bool(re.fullmatch(r"\d{1,3}\s?[-–]\s?\d{1,3}", body[0]["text"]))
        if not labels and (cur_n is None or not starts_in_cols):
            cols, cur_n = [], None      # the matrix has ended: no row labels and no value ranges on this page
            continue
        used.add(pno)
        for w in words:
            if w["top"] <= hdr_top + 12 and hdr_top >= 0 or w["x0"] < first_x - 8 or "://" in w["text"]:
                continue
            n = cur_n
            for top, num in labels:
                if w["top"] >= top - 2:
                    n = num
            if n is None or w["bottom"] > page.height - 30:
                continue
            idx = max((i for i, (x, _) in enumerate(cols) if w["x0"] >= x - 6), default=None)
            if idx is None:
                continue
            key = (cols[idx][1], n)
            if key not in blocks:
                blocks[key] = {"words": [], "page": pno}
                order.append(key)
            blocks[key]["words"].append((pno, round(w["top"] / 3), w["x0"], w["text"]))
        if labels:
            cur_n = labels[-1][1]
    out: list[ChannelDraft] = []
    modes = list(dict.fromkeys(m for m, _ in order))
    if len(modes) < 2:
        return [], set()
    for mode in modes:
        for (m, n), blk in sorted(((k, v) for k, v in blocks.items() if k[0] == mode), key=lambda kv: kv[0][1]):
            text = clean(" ".join(t[3] for t in sorted(blk["words"])))
            if not text:
                continue
            ch = ChannelDraft([n], "", page=blk["page"], heading=mode + " mode")
            found = list(_RANGE_IN_TEXT.finditer(text))
            for f in found:
                ch.ranges.append(Range(int(f.group(1)), int(f.group(2)), clean(f.group(3))))
            ch.name = clean(found[0].group(3)) if found and found[0].group(3).strip() else text
            if len(found) > 1:
                stems = [re.sub(r"\s*\d+\s*[A-Za-z%]{0,3}\b", "", clean(f.group(3))).strip(" ,;.") for f in found]
                top = max(set(stems), key=stems.count) if stems else ""
                if top and stems.count(top) >= 3:
                    ch.name = top      # the label repeated on most value rows names the channel (e.g. 'color temperature')
                ch.notes.append("MATRIX-NAME: channel name derived from the value labels; verify")
            out.append(ch)
    return out, used


def _stem_name(text: str) -> tuple[str, list[Range]]:
    """Channel name and value ranges from a free-text function cell ('Total dimming', or '0-4 off\n5-54 Main light effect 1 ...')."""
    text = clean(text)
    found = list(_RANGE_IN_TEXT.finditer(text))
    rngs = [Range(int(f.group(1)), int(f.group(2)), clean(f.group(3))) for f in found]
    head = text[:found[0].start()].strip(" ,;:") if found else text
    if head:
        return head, rngs
    if len(rngs) > 1:
        stems = [re.sub(r"\s*\d+\s*[A-Za-z%]{0,3}\b", "", r.label).strip(" ,;.") for r in rngs]
        top = max(set(stems), key=stems.count)
        if top and stems.count(top) >= 2:
            return top, rngs
    return (rngs[0].label if rngs else ""), rngs


def dual_columns_to_channels(rows: list[list[str | None]], page: int | None, state: dict) -> bool:
    """Table with one channel-number column per mode (header '7CH | 15CH' or a label row '11 CH | 6 CH').
    Position decides the mode: a number under the 7CH column is a 7CH channel. State carries the mode columns across pages.
    Returns True when the table was consumed (its channels are stored in state['modes'])."""
    rows = [[clean(c) for c in r] for r in rows if r and any(clean(c) for c in r)]
    if not rows:
        return False
    body = rows
    for hi in range(min(2, len(rows))):
        idx = [i for i, c in enumerate(rows[hi]) if _HDR_MODE.match(c.replace(" ", ""))]
        if len(idx) >= 2:
            state["cols"] = [(i, re.sub(r"\s+", "", rows[hi][i]).upper()) for i in idx]
            roles = _columns(rows[0]) if hi == 1 else {}
            state["name_col"] = roles.get("name")
            state["val_col"] = roles.get("value")
            state["res_col"] = next((j for j, c in enumerate(rows[0]) if re.search(r"(?i)result|descr|remark|note", c or "")), None) if hi == 1 else None
            body = rows[hi + 1:]
            break
    cols = state.get("cols")
    if not cols:
        return False
    last_cols_idx = max(i for i, _ in cols)
    prev_made: list[ChannelDraft] = state.get("prev", [])
    for r in body:
        made: list[ChannelDraft] = []
        tokens = []
        for i, label in cols:
            spec = parse_channel_spec(r[i]) if i < len(r) and r[i] else None
            if spec:
                tokens.append((label, spec))
        rest = [c for j, c in enumerate(r) if j > last_cols_idx and c]
        nc, vc, rc = state.get("name_col"), state.get("val_col"), state.get("res_col")
        if nc is not None and vc is not None and nc < len(r) and vc < len(r):
            rng = parse_range(r[vc]) if r[vc] else None
            text = r[nc]                                      # header gave the roles: function column only
            extra = r[rc] if rc is not None and rc < len(r) else ""
        else:
            rng = next((parse_range(c) for c in rest if parse_range(c)), None)
            text = " ".join(c for c in rest if not (parse_range(c) and c == next((x for x in rest if parse_range(x)), None)))
            extra = ""
        if not tokens:
            if prev_made and (rest or any(r)):
                for ch in prev_made:
                    nm, rngs = _stem_name(" ".join(c for c in r if c))
                    ch.ranges += rngs
                    if rng and not rngs:
                        ch.ranges.append(Range(rng[0], rng[1], text))
            elif not prev_made and text and rng:
                tokens = [(cols[0][1], [1])]     # first row of the table: channel number cell empty (channel 1 of the first mode)
            else:
                continue
        for label, spec in tokens:
            nm, rngs = _stem_name(text)
            ch = ChannelDraft(list(spec), nm or text or f"Channel {spec[0]}", page=page, heading=label)
            if rng and not any(x.lo == rng[0] and x.hi == rng[1] for x in rngs):
                ch.ranges.insert(0, Range(rng[0], rng[1], extra))
            ch.ranges += rngs
            ch.src_row = state["rowno"] = state.get("rowno", 0) + (0 if made else 1)
            state.setdefault("modes", {}).setdefault(label, []).append(ch)
            made.append(ch)
        if made:
            prev_made = made
    state["prev"] = prev_made
    return True


def rows_to_channels(rows: list[list[str | None]], page: int | None = None, heading: str = "", prev: ChannelDraft | None = None) -> list[ChannelDraft]:
    """Interpret one table. Blank channel cells continue the previous channel (merged-cell layouts)."""
    rows = [[clean(c) for c in r] for r in rows if r and any(clean(c) for c in r)]
    if not rows:
        return []
    cols = _columns(rows[0])
    if cols and "channel" not in cols and any(parse_channel_spec(c) for c in rows[0][:1]):
        cols = {}   # first cell is a channel number: a data row whose text happens to contain 'value'/'name'
    if cols and "channel" in cols and cols["channel"] < len(rows[0]) and parse_channel_spec(rows[0][cols["channel"]]):
        cols = {}   # 'CH 4' is a data row, not a header: the table has no header row
    has_header = bool(cols)
    body = rows[1:] if cols else rows
    modes_hdr: list[str] = []
    if cols and body and sum(bool(re.fullmatch(r"\d{1,3}\s?CH", c, flags=re.I)) for c in body[0]) >= 2:
        modes_hdr = [c for c in body[0] if re.fullmatch(r"\d{1,3}\s?CH", c, flags=re.I)]
        body = body[1:]     # row of mode labels ('11 CH | 6 CH'): only the first listed mode's numbering is read
        heading = heading or modes_hdr[0]
    if "channel" not in cols:  # infer: first column holds channel specs, last text-heavy column is the name
        cols = {"channel": 0}
        width = max(len(r) for r in rows)
        for i in range(1, width):
            sample = [r[i] for r in body if len(r) > i and r[i]]
            if sample and sum(parse_range(s) is not None for s in sample) >= len(sample) / 2:
                cols.setdefault("value", i)
            elif sample:
                cols.setdefault("name", i)
    out: list[ChannelDraft] = []
    cur: ChannelDraft | None = prev if not has_header else None   # a header-less table continues the previous page's last channel
    for r in body:
        if cur is not None and r and all(re.fullmatch(r"\.{2,}|…+|\.\s?\.\s?\.", (c or "").strip()) for c in r if (c or "").strip()) and any((c or "").strip() for c in r):
            cur.notes.append("PDF-ELIDED: the manual skips channels after this one ('...'); fill them in from the pattern")
            continue
        def cell(key):
            i = cols.get(key)
            return r[i] if i is not None and i < len(r) else ""
        offsets = parse_channel_spec(cell("channel")) if cell("channel") else None
        rng = parse_range(cell("value")) if cell("value") else None
        label_cells = [c for i, c in enumerate(r) if i not in (cols.get("channel"), cols.get("value")) and c]
        name = cell("name") or (label_cells[0] if label_cells else "")
        if not name and cell("value") and rng is None:
            name = cell("value")      # the function text landed in the value column
        if not offsets and not out and has_header and name and not cell("channel") and rng:
            offsets = [1]   # first row of a merged-cell table: the channel-number cell is empty (channel 1)
        if offsets and cur and offsets == cur.offsets and not rng:
            continue      # '15 | … | note': the same channel continues (ellipsis/continuation row)
        if offsets and cur and offsets == cur.offsets and rng:
            # the same channel number repeated on every value row (no merged cell): another range of the same channel
            cur.ranges.append(Range(rng[0], rng[1], " ".join(x for x in (name, label_extra(r, cols)) if x)))
            continue
        if offsets:
            cur = ChannelDraft(offsets, name, page=page, heading=heading)
            if len(modes_hdr) > 1:
                cur.notes.append(f"PDF-MULTIMODE: table lists modes {', '.join(modes_hdr)}; only the first ({modes_hdr[0]}) was read")
            out.append(cur)
            if rng:
                label = " ".join(c for i, c in enumerate(r) if i not in (cols.get("channel"), cols.get("value"), cols.get("name")) and c)
                cur.ranges.append(Range(rng[0], rng[1], label))
        elif cur and rng:
            label = " ".join(c for i, c in enumerate(r) if i not in (cols.get("channel"), cols.get("value")) and c)
            cur.ranges.append(Range(rng[0], rng[1], label))
    return out


_LINE_RANGE = re.compile(rf"^(\d{{1,5}}\s*(?:{DASH})\s*\d{{1,5}})\s*[:.)\-–]?\s*(.*)$", re.I)
_LINE_CHAN = re.compile(r"^((?:ch(?:an(?:nel)?)?\.?\s*)?\d{1,3}(?:\s*[-–—/+&,]\s*\d{1,3})*)[\s.:)\-–]+([A-Za-zА-Яа-яІіЇїЄє].*)$", re.I)


_LINE_CHAN_RANGE = re.compile(rf"^(ch(?:an(?:nel)?)?\.?\s*\d{{1,3}})\s+(\d{{1,5}}\s*(?:{DASH})\s*\d{{1,5}})\s*(.*)$", re.I)


def _wordy(line: str, limit: int) -> bool:
    return bool(re.fullmatch(r"[A-Za-zА-Яа-яІіЇїЄє][A-Za-zА-Яа-яІіЇїЄє.]*(?: [A-Za-zА-Яа-яІіЇїЄє][A-Za-zА-Яа-яІіЇїЄє.]*){0,%d}" % (limit - 1), line))


def _wrapped_name(lines: list[str], idx: int) -> str:
    """A name that the PDF wrapped around its row ('Rot' above, 'Gobo' below the 'CH14 0-9 White' line)."""
    before = lines[idx - 1] if idx > 0 else ""
    after = lines[idx + 1] if idx + 1 < len(lines) else ""
    parts = [x for x, lim in ((before, 2), (after, 2)) if x and _wordy(x, lim) and not _HEADING.search(x)]
    return " ".join(parts)


def lines_to_channels(lines: list[str], page: int | None = None, prev: ChannelDraft | None = None) -> list[ChannelDraft]:
    """Fallback for tables without ruling lines: classify each line as a channel line or a value-range line."""
    out: list[ChannelDraft] = []
    cur: ChannelDraft | None = prev        # value rows at the top of a page continue the previous page's last channel
    last_hi = prev.ranges[-1].hi if prev is not None and prev.ranges else -1
    heading = ""
    cleaned = [clean(r) for r in lines]
    for idx, raw in enumerate(cleaned):
        line = raw
        if not line:
            continue
        line = re.sub(r"^[\[(]\s*((?:ch(?:an(?:nel)?)?\.?\s*)?\d{1,3})\s*[\])]\s*", r"\1 ", line, flags=re.I)   # '[ CH7 ] Strobe' -> 'CH7 Strobe'
        if _HEADING.search(line) and len(line) < 60 and not _LINE_RANGE.match(line) and not _LINE_CHAN.match(line):
            heading = line
        mcr = _LINE_CHAN_RANGE.match(line)
        if mcr:       # 'CH14 0-9 White': explicit channel label directly followed by its first value range (name is elsewhere)
            offs = parse_channel_spec(mcr.group(1))
            rng = parse_range(mcr.group(2))
            if offs and rng and (not out or offs[0] == max(out[-1].offsets) + 1):
                cur = ChannelDraft(offs, _wrapped_name(cleaned, idx), page=page, heading=heading)
                cur.ranges.append(Range(rng[0], rng[1], clean(mcr.group(3))))
                out.append(cur)
                last_hi = rng[1]
                continue
        mc = _LINE_CHAN.match(line)
        mr = _LINE_RANGE.match(line)
        if mr:
            rng = parse_range(mr.group(1))
            if rng and cur and (rng[0] == 0 or rng[0] == last_hi + 1) and rng[1] <= 65535:
                cur.ranges.append(Range(rng[0], rng[1], clean(mr.group(2))))
                last_hi = rng[1]
                continue
        if mc:
            offsets = parse_channel_spec(mc.group(1))
            expected = (max(out[-1].offsets) + 1) if out else 1
            nm = clean(mc.group(2))
            nm_only = re.sub(rf"\s\d{{1,3}}\s*(?:{DASH})\s*\d{{1,3}}.*$", "", " " + nm).strip() or nm     # 'CTO 0-255' -> 'CTO'
            prose = len(nm.split()) > 6 or re.search(r"[”“\"]", nm) or re.fullmatch(r"(?i)[kmg]?hz|ms|s|v|w|a|%", nm) \
                or (nm_only.isupper() and len(nm_only.split()) >= 2)
            if prose:
                continue
            lone_range = not out and mr and offsets and offsets[0] > 2 and not re.match(r"(?i)ch", line)   # '191-192 Stop' continues a channel from the previous page
            if lone_range:
                continue
            if offsets and (offsets[0] == expected or offsets[0] == 1 or not out):
                inline = re.search(rf"\s(\d{{1,3}}\s*(?:{DASH})\s*\d{{1,3}})(?:\s|$)", " " + nm)
                if inline:        # 'Pan 0-255 0-540(degree)': name, then the first value range on the same line
                    head, rest = nm[:inline.start()].strip(), nm[inline.start():].strip()
                    nm = head or nm
                    cur = ChannelDraft(offsets, nm, page=page, heading=heading)
                    for f in _RANGE_IN_TEXT.finditer(rest):
                        cur.ranges.append(Range(int(f.group(1)), int(f.group(2)), clean(f.group(3))))
                        last_hi = int(f.group(2))
                        break
                else:
                    cur = ChannelDraft(offsets, nm, page=page, heading=heading)
                    last_hi = -1
                out.append(cur)
    return out


# ---------- post-processing ----------
def _merge_fine(chs: list[ChannelDraft]) -> list[ChannelDraft]:
    """'Pan' + 'Pan Fine' on consecutive addresses becomes one 16-bit channel."""
    out: list[ChannelDraft] = []
    for c in chs:
        if out and len(c.offsets) == 1 and len(out[-1].offsets) == 1 and _FINE.search(c.name) and c.offsets[0] == out[-1].offsets[0] + 1:
            base = clean(_FINE.sub("", c.name)).strip(" -/()").lower()
            if base and base == clean(_FINE.sub("", out[-1].name)).strip(" -/()").lower() or not base:
                out[-1].offsets.append(c.offsets[0])
                out[-1].notes.append("PDF-MERGE-FINE: merged fine channel into a 16-bit channel")
                continue
        out.append(c)
    return out


def _finish(c: ChannelDraft) -> ChannelDraft:
    c.name = c.name or f"Channel {c.offsets[0]}"
    if len(c.name) > 40:   # a description, not a name: keep the full text as a note, use its first phrase as the name
        full = c.name
        short = re.split(r"\s*[,:;(]\s*|\s+-\s+", full, maxsplit=1)[0].strip()
        if len(short) > 40:
            short = short[:40].rsplit(" ", 1)[0]
        c.name = short or full[:40]
        c.notes.append(f"PDF-LONGTEXT: full description in the manual: {full}")
    c.attribute, known = guess_attribute(c.name)
    if not known:
        c.notes.append(f"PDF-ATTR-GUESS: attribute '{c.attribute}' was derived from the name; verify")
    return c


def split_candidates(chs: list[ChannelDraft], headings: dict[int, str] | None = None) -> list[Candidate]:
    """A new mode starts when channel numbering restarts at 1 (or goes backwards)."""
    cands: list[Candidate] = []
    cur: Candidate | None = None
    last_end = 0
    for c in chs:
        if cur is not None and cur.channels and c.offsets == cur.channels[-1].offsets and c.page != cur.channels[-1].page:
            known = {(r.lo, r.hi) for r in cur.channels[-1].ranges}      # page break repeats the channel row: same channel continues
            cur.channels[-1].ranges += [r for r in c.ranges if (r.lo, r.hi) not in known]
            if c.page and c.page not in cur.pages:
                cur.pages.append(c.page)
            continue
        if cur is None or c.offsets[0] <= last_end:
            hint = c.heading or (headings or {}).get(c.page or 0, "")
            cur = Candidate(name=hint or f"Mode {len(cands) + 1}")
            cands.append(cur)
        cur.channels.append(c)
        if c.page and c.page not in cur.pages:
            cur.pages.append(c.page)
        last_end = max(c.offsets)
    for k in cands:
        keep: list[ChannelDraft] = []
        for idx, c in enumerate(k.channels):
            tail = k.channels[idx:]
            valuey = sum(bool(re.fullmatch(r"(?i)\d[\d.,]*\s?(?:k?hz|k|%|°)?|null|no function|open|close[d]?|off|on|-", x.name.strip())) for x in tail) / len(tail)
            if keep and c.offsets[0] - max(keep[-1].offsets) > 10 and valuey >= 0.4:
                k.warnings.append(f"PDF-TRUNCATED-JUMP: numbering jumps from {max(keep[-1].offsets)} to {c.offsets[0]}; the rest looks like a value table and was dropped")
                break
            keep.append(c)
        k.channels = keep
        m = re.search(r"(?i)\b(\d{1,3})\s*-?\s*ch(?:annel)?s?\b", k.name)
        if m and keep and max(max(c.offsets) for c in keep) > int(m.group(1)) >= 2:
            n = int(m.group(1))
            k.channels = [c for c in keep if max(c.offsets) <= n]
            k.warnings.append(f"PDF-TRUNCATED-NAME: the mode name says {n} channels; rows numbered above {n} were dropped")
    for k in cands:
        k.channels = [_finish(c) for c in _merge_fine(k.channels)]
        offs = sorted(o for c in k.channels for o in c.offsets)
        if offs != list(range(1, len(offs) + 1)):
            k.warnings.append("PDF-GAPS: channel numbering has gaps or duplicates")
        if k.channels and not any(c.ranges for c in k.channels):
            k.warnings.append("PDF-NO-RANGES: no value ranges were found; every channel is a single full-range function")
        if k.menu_like:
            k.warnings.append("PDF-LOOKS-LIKE-MENU: channel names look like display codes (A001, U255...); this is probably a settings/menu table, not a DMX channel table")
    return [k for k in cands if len(k.channels) >= 2 or any(c.ranges for c in k.channels)]


def tidy(cands: list[Candidate]) -> list[Candidate]:
    """Drop exact duplicates (same channels listed twice) and single-channel fragments when real modes exist."""
    seen: set = set()
    out: list[Candidate] = []
    for k in cands:
        key = tuple((tuple(c.offsets), c.name.lower()) for c in k.channels)
        if key in seen:
            continue
        seen.add(key)
        out.append(k)
    if any(len(k.channels) >= 3 for k in out):
        out = [k for k in out if len(k.channels) >= 2 or any(c.ranges for c in k.channels)]
    return out


def _mode_heading(text: str) -> str:
    found = ""
    for line in text.splitlines():
        m = _HEADING.search(line)
        if m and len(line.strip()) < 60:
            found = clean(line)
    return found


def _garbled(drafts: list[ChannelDraft]) -> bool:
    """A table read whose channels were mangled: a channel's ranges restart (wrapped names / merged cells) or a channel number is skipped."""
    for d in drafts:
        los = [r.lo for r in d.ranges]
        if any(b < a for a, b in zip(los, los[1:])):
            return True
    nums = sorted(n for d in drafts for n in d.offsets)
    return any(b - a > 1 for a, b in zip(nums, nums[1:]))


# ---------- PDF front end ----------
def extract(path: str | Path, progress: Callable[[int, int], bool] | None = None) -> list[Candidate]:
    """Return mode candidates found in the PDF. ``progress(done, total)`` may return False to cancel (-> empty list)."""
    path = Path(path)
    if path.suffix.lower() != ".pdf":
        return extract_document(path)
    import pdfplumber  # imported lazily: heavy, and optional for the rest of the app

    try:
        pdf = pdfplumber.open(path)
    except Exception as exc:
        raise ExtractionError("PDF-OPEN", f"Cannot open PDF: {exc}") from exc
    with pdf:
        total = len(pdf.pages)
        if total == 0:
            raise ExtractionError("PDF-EMPTY", "The PDF has no pages")
        chans: list[ChannelDraft] = []
        headings: dict[int, str] = {}
        try:
            mchans, mpages = matrix_from_words(pdf.pages)
        except Exception:
            mchans, mpages = [], set()
        chans += mchans
        any_text = False
        continued = False
        dual_state: dict = {}
        dual_pages: set[int] = set()
        for i, page in enumerate(pdf.pages, 1):
            if progress and progress(i - 1, total) is False:
                return []
            try:
                text = page.extract_text() or ""
            except Exception:
                continue
            any_text = any_text or bool(text.strip())
            keyword = bool(_KEYWORDS.search(text))
            if i in mpages or not (keyword or continued):
                continued = False
                continue
            headings[i] = _mode_heading(text)
            found: list[ChannelDraft] = []
            prev0 = chans[-1] if chans else None
            prev0_ranges = list(prev0.ranges) if prev0 else []
            try:
                for tb in page.find_tables() or []:
                    top = tb.bbox[1]
                    try:
                        above = page.crop((0, max(0, top - 50), page.width, top)).extract_text() or ""
                    except Exception:
                        above = ""
                    data = tb.extract()
                    if dual_columns_to_channels(data, i, dual_state):
                        continued = True
                        dual_pages.add(i)
                        continue
                    if i in dual_pages:
                        continue
                    found += matrix_to_channels(data, i) or rows_to_channels(data, i, heading=_mode_heading(above), prev=(found[-1] if found else (chans[-1] if chans else None)))
            except Exception:
                pass
            if i in dual_pages:
                chans += found
                continue
            used_lines = False
            if keyword or continued:
                table_ranges = list(prev0.ranges) if prev0 else []
                if prev0:
                    prev0.ranges[:] = prev0_ranges
                lines_found = [c for c in lines_to_channels([ln for ln in text.splitlines() if "..." not in ln], i, prev0)]
                if not any(c.ranges for c in lines_found) and len(lines_found) < 5:
                    lines_found = []        # numbered prose / table of contents, not a channel list
                if lines_found and (not found or (len(found) <= 2 and len(lines_found) > len(found))
                                    or (_garbled(found) and not _garbled(lines_found) and len(lines_found) >= len(found))):
                    found = lines_found
                    used_lines = True
                if prev0 and not used_lines:
                    prev0.ranges[:] = table_ranges
            continued = bool(found)     # a table may continue on the next page even if that page has no DMX keyword
            chans += found
        modes_ = dual_state.get("modes", {})
        for label, drafts in modes_.items():
            if drafts and min(drafts[0].offsets) == 2 and not any(1 in d.offsets for d in drafts):
                # the PDF lost the number of this mode's first row: take the row right above its first channel
                above = next((d for ls, ds in modes_.items() if ls != label for d in ds if getattr(d, "src_row", -9) == getattr(drafts[0], "src_row", -1) - 1), None)
                if above:
                    first = ChannelDraft([1], above.name, page=above.page, heading=label, ranges=list(above.ranges))
                    first.notes.append("PDF-INFERRED: channel 1 taken from the row above (its number cell is missing in the PDF); verify")
                    drafts.insert(0, first)
            chans += drafts
        if progress:
            progress(total, total)
        if not any_text:
            raise ExtractionError("PDF-NO-TEXT", "The PDF has no text layer (scanned?). OCR is not supported.")
    cands = tidy(split_candidates(chans, headings))
    for c in cands:
        c.warnings.insert(0, "PDF-EXTRACT-001: extracted heuristically from a PDF; verify every channel against the manual and the physical fixture")
    return cands


def extract_document(path: str | Path) -> list[Candidate]:
    """CSV/TSV/TXT/XLSX/DOCX source -> mode candidates through the same table logic as PDFs.
    Photos and scans are refused: OCR is not bundled."""
    from . import doc_formats as df
    path = Path(path)
    if path.suffix.lower() == ".d4":
        from . import avolites_d4
        return avolites_d4.candidates(path)
    k = df.kind(path)
    if k == "image":
        raise ExtractionError("DOC-OCR-001", "Photos and scans need OCR, which is not available. Use a PDF with a text layer, a table or a document.")
    if k != "table":
        raise ExtractionError("DOC-FORMAT", f"Unsupported file format: {path.suffix or path.name}")
    try:
        tables, lines = df.read(path)
    except ValueError as exc:
        code, _, msg = str(exc).partition(": ")
        raise ExtractionError(code, msg or str(exc)) from exc
    chans: list[ChannelDraft] = []
    for t in tables:
        chans += rows_to_channels(t, None)
    if not chans and lines:
        chans = lines_to_channels(lines, None)
    if not chans:
        raise ExtractionError("DOC-NO-CHANNELS", "No channel table was found in the document")
    cands = split_candidates(chans)
    for c in cands:
        c.warnings.insert(0, f"DOC-EXTRACT-001: extracted from {path.suffix.lower()} document; verify every channel against the manufacturer's manual")
    return cands


def document_text(path: str | Path, limit: int = 60_000) -> str:
    """Plain text of a source document for the AI analyzers: DMX-relevant PDF pages first, then the rest, up to `limit`."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        import pdfplumber
        try:
            pdf = pdfplumber.open(path)
        except Exception as exc:
            raise ExtractionError("PDF-OPEN", f"Cannot open PDF: {exc}") from exc
        with pdf:
            pages = [(i, p.extract_text() or "") for i, p in enumerate(pdf.pages, 1)]
        pages.sort(key=lambda ip: (not _KEYWORDS.search(ip[1]), ip[0]))
        out, size = [], 0
        for i, t in pages:
            if not t.strip():
                continue
            chunk = f"[page {i}]\n{t}\n"
            if size + len(chunk) > limit:
                break
            out.append(chunk); size += len(chunk)
        text = "".join(out)
    else:
        from . import doc_formats as df
        try:
            tables, lines = df.read(path)
        except ValueError as exc:
            code, _, msg = str(exc).partition(": ")
            raise ExtractionError(code, msg or str(exc)) from exc
        text = "\n".join(" | ".join(r) for t in tables for r in t) + "\n" + "\n".join(lines)
    if not text.strip():
        raise ExtractionError("PDF-NO-TEXT", "The document has no readable text (scanned?). OCR is not supported.")
    return text[:limit]
