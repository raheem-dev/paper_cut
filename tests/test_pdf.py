from io import BytesIO

import pytest
from PIL import Image
from pdfs import make_pdf

from paper_cut import pdf
from paper_cut.pdf import PdfError, _is_garbage, extract_blocks, reading_order, render_page

LOREM = "This sentence is long enough to count as ordinary text in a paper about matching. " * 3


def test_two_columns_are_read_left_then_right_between_full_width_bands():
    title, left1, left2, right1, wide, left3 = (
        [50, 50, 560, 70], [50, 100, 290, 200], [50, 210, 290, 300],
        [310, 90, 550, 300], [50, 320, 560, 400], [50, 420, 290, 500])
    boxes = [right1, left2, wide, title, left3, left1]
    assert [boxes[i] for i in reading_order(boxes, 612)] == [title, left1, left2, right1, wide, left3]


def test_blocks_are_numbered_and_page_numbers_dropped():
    def draw(page, n):
        page.insert_text((50, 100), "1. Introduction", fontname="hebo", fontsize=12)
        page.insert_textbox((50, 130, 290, 400), LOREM, fontsize=10)
        page.insert_text((300, 760), str(n + 1), fontsize=10)

    blocks, pages = extract_blocks(make_pdf(draw, pages=2))
    assert [b.id for b in blocks] == ["b1", "b2", "b3", "b4"]
    assert [b.kind for b in blocks] == ["heading", "text", "heading", "text"]
    assert [b.page for b in blocks] == [1, 1, 2, 2]
    assert len(pages) == 2


def test_hidden_figure_data_is_removed_but_words_and_links_stay():
    assert _is_garbage("ysyoDQ8gG0PfCEBIBLGTDKrqQ83hsUe73hTgsP0")
    assert _is_garbage("moY=</latexit>")
    assert not _is_garbage("https://github.com/Some/LongRepositoryName123456789")
    assert not _is_garbage("representation")


def test_scans_and_broken_files_give_a_clear_error():
    with pytest.raises(PdfError, match="scan"):
        extract_blocks(make_pdf(lambda page, n: None))
    with pytest.raises(PdfError, match="could not be opened"):
        extract_blocks(b"not a pdf")


def test_a_damaged_page_gives_a_clear_error(monkeypatch):
    def broken(page):
        raise RuntimeError("cannot read page")

    monkeypatch.setattr(pdf, "_page_pieces", broken)
    with pytest.raises(PdfError, match="could not be read"):
        extract_blocks(make_pdf(lambda page, n: page.insert_text((50, 100), LOREM)))


def test_ieee_style_headings_captions_and_authors():
    def draw(page, n):
        page.insert_text((150, 60), "A. Demo and B. Example", fontname="tiro", fontsize=11)
        page.insert_textbox((50, 80, 290, 200), "Abstract—" + LOREM, fontname="tiro", fontsize=10)
        page.insert_text((50, 220), "II. RELATED WORK", fontname="tiro", fontsize=10)
        page.insert_textbox((50, 230, 290, 330), LOREM, fontname="tiro", fontsize=10)
        page.insert_text((50, 350), "A. Matching Scores", fontname="tiit", fontsize=10)
        page.insert_textbox((50, 360, 290, 460), LOREM, fontname="tiro", fontsize=10)
        page.insert_text((50, 480), "Q K V", fontname="tiit", fontsize=10)
        page.insert_text((320, 100), "TABLE I POSE ESTIMATION ON LOW-TEXTURE SCENES", fontname="tiro", fontsize=8)
        page.insert_textbox((320, 120, 560, 220), LOREM, fontname="tiro", fontsize=10)

    blocks, _ = extract_blocks(make_pdf(draw))
    kinds = {b.text: b.kind for b in blocks}
    assert kinds["II. RELATED WORK"] == "heading"
    assert kinds["A. Matching Scores"] == "heading"
    assert kinds["TABLE I POSE ESTIMATION ON LOW-TEXTURE SCENES"] == "caption"
    assert kinds["A. Demo and B. Example"] != "heading"  # an author line above the abstract
    assert "Q K V" not in [b.text for b in blocks if b.kind == "heading"]  # italic figure labels


def test_a_password_protected_pdf_gives_a_clear_error():
    with pytest.raises(PdfError, match="password protected"):
        extract_blocks(make_pdf(lambda page, n: page.insert_textbox((50, 100, 290, 400), LOREM), password="secret"))


def test_section_numbers_set_apart_from_their_title_are_joined():
    def draw(page, n):
        page.insert_text((50, 100), "4.4", fontname="hebo", fontsize=12)
        page.insert_text((90, 100), "Interpolation", fontname="hebo", fontsize=12)
        page.insert_textbox((50, 115, 290, 400), LOREM, fontsize=10)

    blocks, _ = extract_blocks(make_pdf(draw))
    assert (blocks[0].text, blocks[0].kind) == ("4.4 Interpolation", "heading")


def test_paragraphs_and_a_heading_in_one_column_are_split():
    def draw(page, n):
        page.insert_textbox((50, 100, 290, 180), LOREM, fontsize=10)
        page.insert_textbox((65, 172, 290, 260), LOREM, fontsize=10)  # indented, no space above
        page.insert_text((50, 268), "4. Experiments", fontname="hebo", fontsize=12)
        page.insert_textbox((50, 272, 290, 400), LOREM, fontsize=10)

    blocks, _ = extract_blocks(make_pdf(draw))
    assert [b.kind for b in blocks] == ["text", "text", "heading", "text"]
    assert blocks[2].text == "4. Experiments"


@pytest.mark.parametrize("options", [{}, {"crop": (40, 100, 572, 742)}, {"rotate": 90}],
                         ids=["plain", "cropped", "rotated"])
def test_block_boxes_cover_the_text_of_the_rendered_page(tmp_path, options):
    def draw(page, n):
        page.insert_text((120, 150), "2. Method", fontname="hebo", fontsize=12)
        page.insert_textbox((120, 170, 400, 400), LOREM * 2, fontsize=10)

    path = tmp_path / "paper.pdf"
    path.write_bytes(make_pdf(draw, **options))
    blocks, sizes = extract_blocks(path.read_bytes())
    image = Image.open(BytesIO(render_page(str(path), 1, zoom=2))).convert("L")
    assert image.size == (round(sizes[0]["width"] * 2), round(sizes[0]["height"] * 2))
    dark = image.point(lambda v: 255 if v < 128 else 0)
    inside = Image.new("L", image.size, 0)
    for b in blocks:
        x0, y0, x1, y1 = (round(v * 2) for v in b.bbox)
        inside.paste(255, (x0 - 4, y0 - 4, x1 + 4, y1 + 4))
        assert dark.crop((x0, y0, x1, y1)).getbbox() is not None  # the box holds text
    outside = Image.composite(Image.new("L", image.size, 0), dark, inside)
    assert outside.getbbox() is None  # and no text lies outside the boxes
