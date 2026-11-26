"""S7: OCR for pages with no text layer (AGENT_PLAN S7; BUILD_NOTES Entry 172).

Only pages with no text layer are read here, never a born-digital page: OCR is slower and worse.
Tesseract 5.5.3 does the reading through pytesseract, chosen by the human for its per-word
confidence (`image_to_data`); PyMuPDF renders each page to an image first.

The limits, each tested, and each stated where it stops a page rather than skipped silently:
- **Pages:** at most OCR_MAX_PAGES (20) a document; the rest are "not read: page limit".
- **Time:** at most OCR_DOC_BUDGET_S (120 s) a document. Each page is given what is left, as
  pytesseract's own `timeout`, which kills the Tesseract process rather than leaving it running;
  a page that runs out, and every page after it, is "not read: time limit".
- **Size:** a page is rendered at the highest dpi up to OCR_DPI (300) that keeps it under
  OCR_MAX_PIXELS (25 million), never below OCR_MIN_DPI (150). A page too large even at that is
  "not read: page too large", and a page that cannot be rendered or read is "not read: page
  image could not be read".
- **Confidence:** a page's confidence is the mean of its words' confidences (0 to 100). Below
  OCR_LOW_CONFIDENCE (60, the human's cut-off, fixed before measuring) it is flagged `low`.

Each page is prepared before Tesseract sees it (`prepare`): straightened, then its lighting evened out.
Chosen on a stand-in page before the corpus was measured (BUILD_NOTES Entry 172): without them a page
turned 3 degrees lost its later lines, and one lit unevenly lost the text on its darker side, both at
high confidence, since Tesseract's confidence covers only the words it found.

Handwriting is out of scope: Tesseract is not a handwriting model, and nothing here claims it reads it.
"""

from __future__ import annotations

import logging
import shutil
import statistics
import time

from config import (
    OCR_DOC_BUDGET_S,
    OCR_DPI,
    OCR_LANG,
    OCR_LOW_CONFIDENCE,
    OCR_MAX_PAGES,
    OCR_MAX_PIXELS,
    OCR_MIN_DPI,
    TESSERACT_CMD,
)

log = logging.getLogger(__name__)

# Bumped whenever a change here could change what a page reads as: stored results from another
# version are read again, never reused (eval/s7-ocr-rule.txt measures one version).
OCR_VERSION = "ocr-v1"  # with prepare(): deskew and even lighting

PAGE_LIMIT = "page limit"
TIME_LIMIT = "time limit"
TOO_LARGE = "page too large"
UNREADABLE = "page image could not be read"
UNAVAILABLE = "OCR is not available on this server"
NO_TEXT = "no text found on the page"

# Below this, a page is not worth giving to Tesseract: it would time out the budget for nothing.
MIN_PAGE_SECONDS = 1.0


class OcrUnavailable(RuntimeError):
    pass


def tesseract_cmd() -> str | None:
    """The configured program, or `tesseract` from PATH, or None."""
    if TESSERACT_CMD:
        return TESSERACT_CMD if shutil.which(TESSERACT_CMD) or _exists(TESSERACT_CMD) else None
    return shutil.which("tesseract")


def _exists(path: str) -> bool:
    import os

    return os.path.isfile(path)


def available() -> bool:
    return tesseract_cmd() is not None


def _pytesseract():
    import pytesseract

    cmd = tesseract_cmd()
    if cmd is None:
        raise OcrUnavailable(UNAVAILABLE)
    pytesseract.pytesseract.tesseract_cmd = cmd
    return pytesseract


def render_dpi(width_pt: float, height_pt: float, *, dpi=None, min_dpi=None, max_pixels=None) -> int | None:
    """The dpi to render a page at: the highest up to OCR_DPI under the pixel cap, or None if even
    OCR_MIN_DPI is over it (the page is too large) or the page has no area (it is malformed)."""
    dpi, min_dpi, max_pixels = dpi or OCR_DPI, min_dpi or OCR_MIN_DPI, max_pixels or OCR_MAX_PIXELS
    if not (width_pt > 0 and height_pt > 0):
        return None
    inches = (width_pt / 72) * (height_pt / 72)
    fit = int((max_pixels / inches) ** 0.5)  # pixels = (dpi * w_in) * (dpi * h_in)
    chosen = min(dpi, fit)
    return chosen if chosen >= min_dpi else None


def read_image(image, timeout_s: float) -> dict:
    """One page image: its text in reading order, its mean word confidence and whether that is low.

    Raises TimeoutError when Tesseract is stopped by the timeout (the process is killed by
    pytesseract), and ValueError for an image Tesseract cannot read."""
    pt = _pytesseract()
    try:
        data = pt.image_to_data(image, lang=OCR_LANG, output_type=pt.Output.DICT, timeout=timeout_s)
    except RuntimeError as err:  # pytesseract's TesseractError is one too
        if "timeout" in str(err).lower():
            raise TimeoutError(TIME_LIMIT) from err
        raise ValueError(UNREADABLE) from err
    return words_to_page(data)


def words_to_page(data: dict) -> dict:
    """image_to_data's columns to a page: words with a confidence (conf >= 0) and text, grouped
    by block, paragraph and line in Tesseract's reading order."""
    lines: dict[tuple, list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(data.get("text", [])):
        word = (word or "").strip()
        try:
            conf = float(data["conf"][i])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if not word or conf < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
        confs.append(conf)
    paragraphs: dict[tuple, list[str]] = {}
    for (block, par, _line), words in lines.items():  # dicts keep Tesseract's order
        paragraphs.setdefault((block, par), []).append(" ".join(words))
    text = "\n\n".join("\n".join(ls) for ls in paragraphs.values())
    confidence = round(statistics.mean(confs), 1) if confs else 0.0
    return {"text": text, "confidence": confidence, "low": confidence < OCR_LOW_CONFIDENCE, "words": len(confs)}


SKEW_RANGE, SKEW_STEP = 5.0, 0.25  # degrees: the tilt looked for, either way, and how finely


def skew_angle(image) -> float:
    """The rotation that best lines the text up in rows: the angle at which the row sums of the dark
    pixels vary most, tried every SKEW_STEP degrees within SKEW_RANGE, on a copy at most 800 px."""
    import numpy as np
    from PIL import Image

    small = image.copy()
    small.thumbnail((800, 800))
    a = np.asarray(small, dtype=np.float32)
    ink = Image.fromarray(((a < a.mean() - 20) * 255).astype(np.uint8))
    best_angle, best_score = 0.0, -1.0
    steps = int(round(2 * SKEW_RANGE / SKEW_STEP)) + 1
    for k in range(steps):
        angle = -SKEW_RANGE + k * SKEW_STEP
        rows = np.asarray(ink.rotate(angle, resample=Image.BILINEAR, fillcolor=0), dtype=np.float32).sum(axis=1)
        score = float(np.var(rows))
        if score > best_score:
            best_angle, best_score = angle, score
    return best_angle


def even_lighting(image):
    """Divide the page by a heavily blurred copy of itself, so a side lit darker reads like the rest."""
    import numpy as np
    from PIL import Image, ImageFilter

    a = np.asarray(image, dtype=np.float32)
    background = np.asarray(image.filter(ImageFilter.GaussianBlur(radius=max(image.size) // 30)), dtype=np.float32)
    return Image.fromarray(np.clip(a / np.maximum(background, 1) * 255, 0, 255).astype(np.uint8), "L")


def prepare(image):
    """Straighten, then even the lighting. Returns the image and the angle it was turned by."""
    from PIL import Image

    angle = skew_angle(image)
    if angle:
        image = image.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    return even_lighting(image), angle


def page_image(page, dpi: int):
    """A PIL image of one PyMuPDF page at `dpi`, in greyscale."""
    import pymupdf
    from PIL import Image

    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)


def ocr_pages(document, page_numbers: list[int], *, budget_s=None, max_pages=None, clock=time.monotonic,
              reader=read_image) -> dict:
    """OCR the given pages (0-based) of a PyMuPDF document, within the limits.

    Returns {"version", "pages": [{page, text, confidence, low, words, dpi}], "unread": [{page, reason}],
    "seconds"}; `page` is 1-based, as everywhere else in extraction."""
    budget_s = OCR_DOC_BUDGET_S if budget_s is None else budget_s
    max_pages = OCR_MAX_PAGES if max_pages is None else max_pages
    started = clock()
    pages: list[dict] = []
    unread: list[dict] = []
    todo = list(page_numbers)
    for n in todo[max_pages:]:
        unread.append({"page": n + 1, "reason": PAGE_LIMIT})
    out_of_time = False
    for n in todo[:max_pages]:
        left = budget_s - (clock() - started)
        if out_of_time or left < MIN_PAGE_SECONDS:
            out_of_time = True
            unread.append({"page": n + 1, "reason": TIME_LIMIT})
            continue
        try:
            page = document[n]
            dpi = render_dpi(page.rect.width, page.rect.height)
            if dpi is None:
                reason = TOO_LARGE if page.rect.width > 0 and page.rect.height > 0 else UNREADABLE
                unread.append({"page": n + 1, "reason": reason})
                continue
            image, angle = prepare(page_image(page, dpi))
        except Exception as err:  # noqa: BLE001 - anything a student uploads; one page must not end the run
            log.warning("page %d could not be rendered for OCR (%s)", n + 1, type(err).__name__)
            unread.append({"page": n + 1, "reason": UNREADABLE})
            continue
        # Rendering and preparing count against the budget too: Tesseract gets what is left after them.
        left = budget_s - (clock() - started)
        if left < MIN_PAGE_SECONDS:
            out_of_time = True
            unread.append({"page": n + 1, "reason": TIME_LIMIT})
            continue
        try:
            read = reader(image, left)
        except TimeoutError:
            out_of_time = True
            unread.append({"page": n + 1, "reason": TIME_LIMIT})
            continue
        except ValueError:
            unread.append({"page": n + 1, "reason": UNREADABLE})
            continue
        except Exception as err:  # noqa: BLE001 - a page that fails is listed as not read, never dropped with the job
            log.warning("page %d could not be read by OCR (%s)", n + 1, type(err).__name__)
            unread.append({"page": n + 1, "reason": UNREADABLE})
            continue
        if not read["words"]:
            # Nothing found: a blank page, or one too faint to read. Listed, never silently left out.
            unread.append({"page": n + 1, "reason": NO_TEXT})
            continue
        pages.append({"page": n + 1, "dpi": dpi, "deskew": angle, **read})
    unread.sort(key=lambda u: u["page"])
    return {"version": OCR_VERSION, "pages": pages, "unread": unread, "seconds": round(clock() - started, 2)}
