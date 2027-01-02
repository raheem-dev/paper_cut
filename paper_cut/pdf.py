"""Turn a PDF into ordered, numbered text blocks, and render its pages.

Blocks are what everything else refers to: the model cites them and the page highlights
them. The steps are: read the text pieces of each page, drop page numbers and running
headers, label each piece (text, heading, caption or label), put stray equation bits
back, and number the pieces in reading order.

The rules are tuned for one- and two-column papers. They are rules of thumb and can be
wrong.
"""

from __future__ import annotations

import io
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass

import pdfplumber
import pypdfium2
from pdfminer.layout import LTChar, LTTextBoxHorizontal, LTTextLineHorizontal

_render_lock = threading.Lock()  # PDFium does not support use by several threads at once

# Font names of bold and italic text. Computer Modern, LaTeX's default font, names its bold
# CMBX, CMMIB and CMBSY, and its italic CMTI, CMMI (maths) and CMSY (symbols).
BOLD_FONT = re.compile(r"bold|medi|heavy|black|\bbx|^cm(bx|mib|bsy)", re.I)
ITALIC_FONT = re.compile(r"ital|obli|^cm(ti|mi|sy)", re.I)

# Text with fewer characters than this per page on average means a scanned PDF.
MIN_CHARS_PER_PAGE = 200
# A piece shorter than this is a figure label or a stray bit of an equation.
FRAGMENT_CHARS = 25

# "3.1 Method", "A. Setup", and the Roman numerals of IEEE papers: "IV. EXPERIMENTS".
NUMBERED_HEADING = re.compile(r"^([A-Z]|\d{1,2}|[IVX]{1,4}\.)(\.\d{1,2})*\.?\s+[A-Z]")
# "A. Setup" or "IV. EXPERIMENTS": a number or letter followed by a dot.
DOTTED_NUMBER = re.compile(r"^([A-Z]|[IVX]{1,4}|\d{1,2}(\.\d{1,2})*)\.\s")
PLAIN_HEADING = re.compile(
    r"^(abstract|introduction|related works?|background|methods?|experiments?|results|discussion"
    r"|conclusions?|references|acknowledge?ments?|appendix|supplementary material)\b.{0,20}$",
    re.IGNORECASE,
)


class PdfError(ValueError):
    """The PDF cannot be used; the message is meant for the user."""


@dataclass
class Block:
    """One piece of the paper's text and its place on the page.

    The box uses PDF points, measured from the top left of the page.
    """
    id: str
    page: int  # 1-based
    bbox: list[float]  # x0, y0, x1, y1 in PDF points
    text: str
    kind: str  # "text", "heading", "caption" or "label" (text inside a figure)

    def to_dict(self) -> dict:
        """The block as a plain dict, as it is saved and sent to the page."""
        return asdict(self)


@dataclass
class _Piece:
    """A block before it is numbered.

    *size* is its largest font size. *bold* and *italic* are true if all of its lines are.
    """
    bbox: list[float]
    text: str
    size: float
    bold: bool
    kind: str = "text"
    italic: bool = False


def _is_garbage(token: str) -> bool:
    """Encoded data that some figure tools hide in a PDF (long, no URL, mixed case)."""
    if "latexit" in token:
        return True
    if len(token) < 30 or re.search(r"https?:|www\.|\.(com|org|io|net)\b", token):
        return False
    return all(re.search(c, token) for c in ("[a-z]", "[A-Z]", r"\d")) and "-" not in token


LIGATURES = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"})


def _join_lines(lines: list[str]) -> str:
    """Join the lines of a piece into one string.

    Splits ligatures such as "fi" into letters, rejoins words hyphenated at a line end,
    and drops control characters, glyphs without a character ("(cid:82)") and hidden figure
    data. A real hyphen at a line end is lost too ("self-" + "attention" becomes "selfattention").
    """
    out = ""
    for line in lines:
        line = re.sub(r"[\x00-\x08\x0b-\x1f]|\(cid:\d+\)", "", line.translate(LIGATURES))
        line = " ".join(t for t in line.split() if not _is_garbage(t))
        if not line:
            continue
        if re.search(r"[a-z]-$", out) and line[0].islower():
            out = out[:-1] + line
        else:
            out = f"{out} {line}" if out else line
    return out.strip()


def _looks_like_heading(text: str) -> bool:
    """True if *text* reads like a section heading.

    That means short, and either numbered ("3.1 Method") or a standard title ("Abstract").
    """
    return len(text) < 110 and bool(NUMBERED_HEADING.match(text) or PLAIN_HEADING.match(text))


def _union(a: list[float], b: list[float]) -> list[float]:
    """The smallest box that holds both boxes."""
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def _touches(a: list[float], b: list[float], pad: float) -> bool:
    """True if the boxes overlap or lie within *pad* points of each other."""
    return (a[0] - pad < b[2] and b[0] - pad < a[2]
            and a[1] - pad < b[3] and b[1] - pad < a[3])


def _font(char: LTChar) -> str:
    """The font's name without the subset prefix, as in "ABCDEF+CMBX10"."""
    return char.fontname.split("+", 1)[-1]


def _part(line: LTTextLineHorizontal, place, width: float, height: float) -> tuple | None:
    """A line of pdfminer as (text, chars), or None if it is empty, rotated or off the page.

    *place* turns pdfminer's box, measured from the bottom, into one measured from the top
    left of the page as it is shown, which is *width* by *height*. Characters outside it,
    such as hidden text of a figure, are left out.
    """
    def shown(item) -> bool:
        x0, y0, x1, y1 = place(item.bbox)
        return 0 <= (x0 + x1) / 2 <= width and 0 <= (y0 + y1) / 2 <= height

    items = [x for x in line if not isinstance(x, LTChar) or shown(x)]
    chars = [c for c in items if isinstance(c, LTChar) and c.get_text().strip()]
    if not chars or sum(c.upright for c in chars) < 0.5 * len(chars):  # rotated text (arXiv stamp)
        return None
    return "".join(x.get_text() for x in items).strip(), chars


def _baseline(chars: list[LTChar], place) -> float:
    """Where the full-size characters stand, so raised or lowered maths does not move it."""
    size = max(c.size for c in chars)
    bottoms = sorted(place(c.bbox)[3] for c in chars if c.size >= 0.9 * size)
    return bottoms[len(bottoms) // 2]


def _rows(parts: list[tuple], place) -> list[tuple]:
    """Lines as they are seen: (text, box, size, bold, italic, baseline).

    pdfminer breaks a line where inline maths is raised or lowered, and may put the bits out
    of order, so the bits that stand on one baseline are joined from left to right.
    """
    placed = sorted(((text, chars, _baseline(chars, place)) for text, chars in parts), key=lambda x: x[2])
    rows: list[list] = []
    for part in placed:
        size = max(c.size for c in part[1])
        x0, x1 = min(c.x0 for c in part[1]), max(c.x1 for c in part[1])
        row = rows[-1] if rows else None
        if (row and abs(part[2] - row[0][2]) < 0.4 * size
                and all(x1 <= min(c.x0 for c in p[1]) or x0 >= max(c.x1 for c in p[1]) for p in row)):
            row.append(part)
        else:
            rows.append([part])
    result = []
    for row in rows:
        row.sort(key=lambda p: min(c.x0 for c in p[1]))
        chars = [c for p in row for c in p[1]]
        count = len(chars)
        box = place(chars[0].bbox)
        for c in chars[1:]:
            box = _union(box, place(c.bbox))
        result.append((" ".join(p[0] for p in row), box, max(c.size for c in chars),
                       sum(bool(BOLD_FONT.search(_font(c))) for c in chars) > 0.8 * count,
                       sum(bool(ITALIC_FONT.search(_font(c))) for c in chars) > 0.8 * count,
                       _baseline(chars, place)))
    return result


def _page_pieces(page: pdfplumber.page.Page) -> list[_Piece]:
    """Text pieces of one page, split into paragraphs, with headings on their own."""
    height = page.mediabox[3] - page.mediabox[1]
    left, top = page.cropbox[0], page.cropbox[1]  # what is shown, and so what is rendered
    width, shown_height = page.cropbox[2] - left, page.cropbox[3] - top

    def place(box) -> list[float]:
        x0, y0, x1, y1 = box
        return [x0 - left, height - y1 - top, x1 - left, height - y0 - top]

    pieces = []
    for raw in page.layout:
        if not isinstance(raw, LTTextBoxHorizontal):
            continue
        lines = _rows([x for x in (_part(line, place, width, shown_height) for line in raw
                                   if isinstance(line, LTTextLineHorizontal)) if x is not None], place)
        box_left = min((x[1][0] for x in lines), default=0)
        box_right = max((x[1][2] for x in lines), default=0)
        steps = sorted(b[5] - a[5] for a, b in zip(lines, lines[1:]))
        usual_step = steps[len(steps) // 2] if len(steps) >= 2 else None
        groups: list[list] = []
        for line in lines:
            stands_out = _stands_out(line)
            indent = line[1][0] - box_left
            if not groups:
                groups.append([line])
            elif usual_step and line[5] - groups[-1][-1][5] > usual_step + 0.3 * line[2]:
                groups.append([line])  # more space than between the other lines: a new paragraph
            elif (0.8 * line[2] <= indent <= 3 * line[2] and groups[-1][-1][1][0] - box_left < 0.5 * line[2]
                    and (groups[-1][-1][1][2] < box_right - 2 * line[2]
                         or groups[-1][-1][0].rstrip().endswith((".", ":", "?", "!")))):
                groups.append([line])  # an indented line after the end of a sentence: a new paragraph
            elif stands_out and not _stands_out(groups[-1][-1]) and _looks_like_heading(_join_lines([line[0]])):
                groups.append([line])  # a heading under the paragraph it was put with
            elif (not stands_out and all(_stands_out(x) for x in groups[-1])
                    and line[1][1] >= groups[-1][-1][1][3] - 3
                    and _looks_like_heading(_join_lines([x[0] for x in groups[-1]]))):
                groups.append([line])  # the paragraph under a heading
            else:
                groups[-1].append(line)
        for group in groups:
            text = _join_lines([x[0] for x in group])
            if not text:
                continue
            bbox = group[0][1]
            for x in group[1:]:
                bbox = _union(bbox, x[1])
            pieces.append(_Piece(bbox, text, max(x[2] for x in group), all(x[3] for x in group),
                                 italic=all(x[4] for x in group)))
    return _join_numbers(pieces)


def _stands_out(line: tuple) -> bool:
    """True if a line is set apart as a heading may be: bold, italic, or in capitals after a number."""
    text, bold, italic = line[0], line[3], line[4]
    if sum(c.isalpha() for c in text) < 2:  # a maths symbol or a number on its own
        return False
    return bold or italic or (_is_upper(text) and bool(DOTTED_NUMBER.match(text)))


# A section number on its own: "1", "4.4", "IV." or "A.".
SECTION_NUMBER = re.compile(r"^([A-Z]|\d{1,2}|[IVX]{1,4})(\.\d{1,2})*\.?$")


def _join_numbers(pieces: list[_Piece]) -> list[_Piece]:
    """Join a section number to the title to its right, when they were read as two pieces."""
    for number in [p for p in pieces if SECTION_NUMBER.match(p.text)]:
        height = number.bbox[3] - number.bbox[1]
        title = next((p for p in pieces if p is not number and p.text[:1].isupper()
                      and 0 <= p.bbox[0] - number.bbox[2] < 4 * height
                      and abs((p.bbox[1] + p.bbox[3]) - (number.bbox[1] + number.bbox[3])) < height), None)
        if title is not None:
            title.text = f"{number.text} {title.text}"
            title.bbox = _union(number.bbox, title.bbox)
            title.size = max(title.size, number.size)
            pieces.remove(number)
    return pieces


def _is_upper(text: str) -> bool:
    """True if the words after a heading's number are in capitals, as in "II. RELATED WORK"."""
    letters = [c for c in text.split(maxsplit=1)[-1] if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


def _classify(pieces: list[_Piece], body_size: float) -> None:
    """Set the kind of each piece.

    A heading must read like one and stand out from the body text: bold, italic, in
    capitals, or larger than *body_size*.
    """
    for p in pieces:
        if (re.match(r"^(figure|fig\.|table|algorithm)\s*[\dA-Z]+\s*[:.|]", p.text, re.I)
                or re.match(r"^TABLE\s+[IVXL]+\s+[A-Z]", p.text)):  # IEEE: "TABLE II RESULTS ON ..."
            p.kind = "caption"
        elif _looks_like_heading(p.text) and (p.bold or p.size > body_size + 0.5 or (
                # Italic or capitals alone is weaker evidence, so a dotted number is needed too.
                # This keeps italic figure labels such as "Q K V" out.
                (p.italic or _is_upper(p.text)) and DOTTED_NUMBER.match(p.text))):
            p.kind = "heading"
        elif len(p.text) < FRAGMENT_CHARS:
            p.kind = "label"


def _is_above_caption(piece: _Piece, solid: list[_Piece]) -> bool:
    """True if the next thing below *piece* in its column is a figure or table caption."""
    below = [p for p in solid if p.bbox[1] >= piece.bbox[1] and p is not piece
             and p.bbox[0] < piece.bbox[2] and piece.bbox[0] < p.bbox[2]]
    return bool(below) and min(below, key=lambda p: p.bbox[1]).kind == "caption"


def _merge_fragments(pieces: list[_Piece]) -> list[_Piece]:
    """Put stray equation bits back in their paragraph, and group the labels of a figure."""
    solid = [p for p in pieces if p.kind != "label"]
    loose = []
    for frag in (p for p in pieces if p.kind == "label"):
        home = next((p for p in solid if p.kind == "text" and _touches(p.bbox, frag.bbox, 1)), None)
        if home:
            home.text += " " + frag.text
            home.bbox = _union(home.bbox, frag.bbox)
        else:
            loose.append(frag)
    clusters: list[_Piece] = []
    for frag in loose:
        near = [c for c in clusters if _touches(c.bbox, frag.bbox, 25)]
        for c in near:
            clusters.remove(c)
            frag = _Piece(_union(c.bbox, frag.bbox), f"{c.text} | {frag.text}", frag.size, False, "label")
        clusters.append(frag)
    for c in clusters:
        if "=" in c.text and not _is_above_caption(c, solid):  # a display equation
            c.kind = "text"
            c.text = c.text.replace(" | ", " ")
    return solid + clusters


def reading_order(boxes: list[list[float]], page_width: float) -> list[int]:
    """Indexes of *boxes* in reading order for a one- or two-column page.

    Boxes that cross the middle split the page into bands. Within a band the left
    column is read before the right one.
    """
    mid = page_width / 2
    margin = page_width * 0.03

    def column(b: list[float]) -> int:
        if b[0] < mid - margin and b[2] > mid + margin:
            return -1  # full width
        return 0 if (b[0] + b[2]) / 2 < mid else 1

    order: list[int] = []
    band: list[int] = []

    def flush() -> None:
        band.sort(key=lambda i: (column(boxes[i]), boxes[i][1], boxes[i][0]))
        order.extend(band)
        band.clear()

    for i in sorted(range(len(boxes)), key=lambda i: (boxes[i][1], boxes[i][0])):
        if column(boxes[i]) == -1:
            flush()
            order.append(i)
        else:
            band.append(i)
    flush()
    return order


def _drop_page_furniture(pages: list[list[_Piece]], heights: list[float]) -> None:
    """Remove page numbers and headers or footers that repeat across pages."""
    def in_margin(p: _Piece, h: float) -> bool:
        return p.bbox[3] < h * 0.08 or p.bbox[1] > h * 0.91

    def key(p: _Piece) -> str:
        return re.sub(r"\d+", "#", p.text)

    seen = Counter(k for pieces, h in zip(pages, heights)
                   for k in {key(p) for p in pieces if in_margin(p, h)})
    for pieces, h in zip(pages, heights):
        pieces[:] = [p for p in pieces if not (in_margin(p, h) and (
            re.fullmatch(r"[\divxl]+", p.text) or seen[key(p)] >= 3))]


def extract_blocks(data: bytes) -> tuple[list[Block], list[dict]]:
    """Return the numbered blocks and the size of each page.

    Sizes are dicts with width and height in PDF points. Raises PdfError if the file is
    not a PDF, is password protected, is damaged, or has almost no text.
    """
    try:
        doc = pdfplumber.open(io.BytesIO(data), laparams={})
        pages_of_doc = doc.pages
    except Exception as exc:
        if "password" in f"{type(exc).__name__} {exc} {exc.__cause__!r}".lower():
            raise PdfError("This PDF is password protected.") from exc
        raise PdfError("This file could not be opened as a PDF.") from exc
    with doc:
        try:
            sizes = [{"width": float(p.cropbox[2] - p.cropbox[0]), "height": float(p.cropbox[3] - p.cropbox[1])}
                     for p in pages_of_doc]
            pages = [_page_pieces(p) for p in pages_of_doc]
        except Exception as exc:
            raise PdfError("This PDF could not be read. It may be damaged.") from exc
    if not pages or sum(len(p.text) for ps in pages for p in ps) < MIN_CHARS_PER_PAGE * len(pages):
        raise PdfError("This PDF has almost no text. It is probably a scan, which is not supported yet.")
    _drop_page_furniture(pages, [s["height"] for s in sizes])

    sizes_by_chars: Counter = Counter()
    for p in (p for ps in pages for p in ps):
        sizes_by_chars[round(p.size, 1)] += len(p.text)
    body_size = sizes_by_chars.most_common(1)[0][0]

    blocks: list[Block] = []
    for number, (pieces, size) in enumerate(zip(pages, sizes), start=1):
        _classify(pieces, body_size)
        pieces = _merge_fragments(pieces)
        for i in reading_order([p.bbox for p in pieces], size["width"]):
            p = pieces[i]
            blocks.append(Block(f"b{len(blocks) + 1}", number,
                                [round(v, 1) for v in p.bbox], p.text, p.kind))
    _no_headings_before_abstract(blocks)
    return blocks, sizes


def _no_headings_before_abstract(blocks: list[Block]) -> None:
    """Above the abstract are the title and authors, so nothing there is a heading.

    This stops an author line such as "A. Smith and B. Jones" from being read as section A.
    """
    for i, b in enumerate(blocks):
        if b.page > 1:
            return
        if re.match(r"^abstract\b", b.text, re.I):
            for earlier in blocks[:i]:
                if earlier.kind == "heading":
                    earlier.kind = "text"
            return


def render_page(path: str, page: int, zoom: float = 2.0) -> bytes:
    """PNG image of one page (1-based). A *zoom* of 2.0 gives 144 dots per inch."""
    with _render_lock:
        doc = pypdfium2.PdfDocument(path)
        try:
            image = doc[page - 1].render(scale=zoom).to_pil()
        finally:
            doc.close()
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()
