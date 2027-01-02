"""Small PDFs for the tests, made with reportlab.

Positions are in PDF points from the top left of the page, as in the app's blocks.
"""

from io import BytesIO

from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

FONTS = {"helv": "Helvetica", "hebo": "Helvetica-Bold", "tiro": "Times-Roman", "tiit": "Times-Italic"}


class Page:
    """One page being drawn. *height* turns top-left positions into reportlab's bottom-left ones."""

    def __init__(self, canvas: Canvas, height: float):
        self.canvas, self.height = canvas, height

    def insert_text(self, point, text, fontname="helv", fontsize=11):
        """One line of *text* whose baseline starts at *point*."""
        self.canvas.setFont(FONTS[fontname], fontsize)
        self.canvas.drawString(point[0], self.height - point[1], text)

    def insert_textbox(self, box, text, fontname="helv", fontsize=11):
        """*text* wrapped to the width of *box*, from its top."""
        x0, y0, x1, _ = box
        font = FONTS[fontname]
        self.canvas.setFont(font, fontsize)
        for i, line in enumerate(simpleSplit(text, font, fontsize, x1 - x0)):
            self.canvas.drawString(x0, self.height - (y0 + fontsize + i * 1.2 * fontsize), line)


def make_pdf(draw, pages=1, width=612, height=792, crop=None, rotate=0, password=None):
    """A PDF of *pages* pages, each drawn by draw(page, number).

    *crop* is a crop box (x0, y0, x1, y1) in PDF coordinates, and *password* encrypts the
    file. With *rotate* 90 the page is shown turned clockwise, as a landscape page is, and the
    text is drawn turned the other way so that it reads normally on the shown page; positions
    are then from the top left of the shown page.
    """
    out = BytesIO()
    canvas = Canvas(out, pagesize=(width, height), encrypt=password)
    for n in range(pages):
        if crop:
            canvas.setCropBox(crop)
        if rotate == 90:
            canvas.setPageRotation(90)
            canvas.rotate(90)  # drawing at (x, -y) then lands at (x, y) of the shown page
            draw(Page(canvas, 0), n)
        else:
            draw(Page(canvas, height), n)
        canvas.showPage()
    canvas.save()
    return out.getvalue()
