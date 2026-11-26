"""S7: the synthetic image cases of s7-ocr-rule.txt (BUILD_NOTES Entry 173). No calls; deterministic; synthetic only.

Built here rather than stored, from PyMuPDF's own bundled fonts (Courier and Helvetica), so they are the same files
on every machine. Each comes with its truth text: what a reader sees in it.

- `phone_jpg()`: a phone photo of a typed page, saved as a JPEG lying on its side with an EXIF orientation tag (6)
  saying how to turn it upright, as a phone does. Degraded at s7_scans's "phone" level.
- `word_file()`: a Word hand-in with a terminal screenshot (light text on dark), a screenshot of code and its
  output, a graph with no text, and a small icon.
- `pdf_file()`: the same pictures in a born-digital PDF with text, the screenshots on page 1, the graph on page 2.

The screenshots are drawn at screen resolution (96 dpi, 11 pt), as a screen capture is.
"""

from __future__ import annotations

import io
import random

import pymupdf
from PIL import Image

import s7_scans

SEED = 20261127

TERMINAL = [
    "$ pytest -q tests/test_booking.py",
    "............",
    "12 passed in 0.42s",
    "$ git log --oneline -1",
    "a41c9e2 Lock the slot row before booking it",
]
CODE = [
    "def reserve(slot_id, user):",
    "    with lock(slot_id):",
    "        if slot_taken(slot_id):",
    "            raise SlotTaken(slot_id)",
    "        return book(slot_id, user)",
    "",
    "Output:",
    "Booked slot 14 for user 3",
    "Slot 14 already taken",
]
PHONE_PAGE = [
    "Week 6 reflection",
    "This week I moved the booking check inside a database transaction.",
    "Before the change, two people could reserve the same slot if they",
    "pressed the button within a few milliseconds of each other.",
    "I reproduced it with a script that sends twenty requests at once.",
    "After the change every request but one is refused with a clear message.",
    "Next week I will add a test that runs the same script in the pipeline.",
]

# The hand-in's own text, around the pictures (Word and PDF alike).
INTRO = "This note explains how the booking service stops two people reserving the same slot."
DESIGN = ("Each reservation takes a lock on the slot's row, checks the slot is still free, and only then writes "
          "the booking. A second request for the same slot waits for the lock and then finds the slot taken.")
TESTS_INTRO = "I ran the tests after the change. The screenshot below is the terminal."
CODE_INTRO = "The function and what it prints when two requests arrive together:"
GRAPH_INTRO = "The graph shows requests per second during the load test."


def _shot(lines: list[str], *, dark: bool) -> bytes:
    """A screenshot: monospaced text at screen resolution, light on dark for a terminal."""
    doc = pymupdf.open()
    page = doc.new_page(width=520, height=20 + 15 * len(lines))
    ground, ink = ((0.05, 0.05, 0.08), (0.85, 0.85, 0.85)) if dark else ((1, 1, 1), (0, 0, 0))
    page.draw_rect(page.rect, color=ground, fill=ground)
    for i, line in enumerate(lines):
        if line:
            page.insert_text((10, 18 + 15 * i), line, fontname="cour", fontsize=11, color=ink)
    png = page.get_pixmap(dpi=96).tobytes("png")
    doc.close()
    return png


def terminal_png() -> bytes:
    return _shot(TERMINAL, dark=True)


def code_png() -> bytes:
    return _shot(CODE, dark=False)


def graph_png() -> bytes:
    """A line graph with axes and no text at all: OCR should find nothing readable in it."""
    rng = random.Random(SEED)
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=240)
    page.draw_line((40, 210), (380, 210), color=(0, 0, 0), width=1.5)
    page.draw_line((40, 210), (40, 20), color=(0, 0, 0), width=1.5)
    points = [(40 + 17 * i, 190 - 150 * (0.3 + 0.6 * i / 20 + 0.1 * rng.random())) for i in range(21)]
    page.draw_polyline(points, color=(0.1, 0.3, 0.8), width=2)
    png = page.get_pixmap(dpi=96).tobytes("png")
    doc.close()
    return png


def icon_png() -> bytes:
    """A 16 x 16 bullet icon: under ocr.MIN_IMAGE_SIDE x MIN_IMAGE_PIXELS, so skipped as small."""
    img = Image.new("RGB", (16, 16), (255, 255, 255))
    for x in range(4, 12):
        for y in range(4, 12):
            img.putpixel((x, y), (30, 120, 60))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def phone_jpg() -> tuple[bytes, str]:
    """The phone photo, stored on its side with EXIF orientation 6, and its truth text."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((60, 80), PHONE_PAGE[0], fontname="helv", fontsize=16)
    for i, line in enumerate(PHONE_PAGE[1:]):
        page.insert_text((60, 120 + 22 * i), line, fontname="helv", fontsize=12)
    pix = page.get_pixmap(dpi=s7_scans.LEVELS["phone"]["dpi"], colorspace=pymupdf.csGRAY, alpha=False)
    doc.close()
    upright = s7_scans.degrade(Image.frombytes("L", (pix.width, pix.height), pix.samples), "phone",
                               random.Random(f"{SEED}|phone-jpg"))
    stored = upright.transpose(Image.Transpose.ROTATE_90)  # what the sensor saw: the page on its side
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise to display
    buf = io.BytesIO()
    stored.save(buf, "JPEG", quality=s7_scans.LEVELS["phone"]["jpeg"], exif=exif)
    return buf.getvalue(), "\n".join(PHONE_PAGE)


def word_file() -> tuple[bytes, dict]:
    """The Word hand-in, and its truth: {"images": {n: text or None}, "near": {n: paragraph}, "small": [n]}."""
    from docx import Document
    from docx.shared import Inches

    d = Document()
    d.add_heading("Preventing double bookings", level=1)
    d.add_paragraph(INTRO)
    d.add_heading("Design", level=2)
    d.add_paragraph(DESIGN)
    d.add_heading("Tests", level=2)
    d.add_paragraph(TESTS_INTRO)
    d.add_picture(io.BytesIO(terminal_png()), width=Inches(5.4))  # image 1
    d.add_paragraph(CODE_INTRO)
    d.add_picture(io.BytesIO(code_png()), width=Inches(5.4))  # image 2
    d.add_heading("Load test", level=2)
    p = d.add_paragraph()
    p.add_run().add_picture(io.BytesIO(icon_png()))  # image 3: a bullet icon in the paragraph's text
    p.add_run(" " + GRAPH_INTRO)
    d.add_picture(io.BytesIO(graph_png()), width=Inches(4))  # image 4
    buf = io.BytesIO()
    d.save(buf)
    truth = {"images": {1: "\n".join(TERMINAL), 2: "\n".join(CODE), 4: None}, "small": [3],
             "near": {1: TESTS_INTRO, 2: CODE_INTRO, 4: GRAPH_INTRO}, "heading": {1: "Tests", 2: "Tests", 4: "Load test"}}
    return buf.getvalue(), truth


def pdf_file() -> tuple[bytes, dict]:
    """The PDF hand-in, and its truth: {"images": {(page, n): text or None}}."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(60, 60, 540, 200), "\n\n".join([INTRO, DESIGN, TESTS_INTRO]), fontsize=11)
    page.insert_image(pymupdf.Rect(60, 210, 450, 300), stream=terminal_png())  # page 1, image 1
    page.insert_textbox(pymupdf.Rect(60, 310, 540, 340), CODE_INTRO, fontsize=11)
    page.insert_image(pymupdf.Rect(60, 345, 450, 480), stream=code_png())  # page 1, image 2
    page2 = doc.new_page()
    page2.insert_textbox(pymupdf.Rect(60, 60, 540, 100), GRAPH_INTRO, fontsize=11)
    page2.insert_image(pymupdf.Rect(60, 110, 360, 290), stream=graph_png())  # page 2, image 1
    data = doc.tobytes()
    doc.close()
    return data, {"images": {(1, 1): "\n".join(TERMINAL), (1, 2): "\n".join(CODE), (2, 1): None}}
