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

Images (Entry 173): a PNG or JPEG attachment is read as one page, its EXIF orientation applied first; a picture
embedded in a Word file, or in a PDF page that has text, is read too, and its text records where it sits (page or
nearest paragraph, and its number). The same caps, timeout and cut-off apply, and an image counts against the page
cap. Icons and bullets (under MIN_IMAGE_SIDE or MIN_IMAGE_PIXELS) are skipped and counted; an image with no words is
listed as "image has no readable text", one whose words are all below the cut-off as "image could not be read
clearly" (Entry 174); any other image type is "unsupported image type".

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
OCR_VERSION = "ocr-v4"  # v1: deskew, lighting; v2: dark inverted, images (173); v3: unclear images (174); v4: no turn at the edge (178)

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
    return {"text": text, "confidence": confidence, "low": confidence < OCR_LOW_CONFIDENCE, "words": len(confs),
            "confident_words": sum(1 for c in confs if c >= OCR_LOW_CONFIDENCE)}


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
    """Light text on a dark ground (a terminal, a dark theme) is turned dark on light first: evening the
    lighting of a dark image would wash it out (BUILD_NOTES Entry 173, on a stand-in). Then straighten,
    then even the lighting. Returns the image and the angle it was turned by."""
    import numpy as np
    from PIL import Image, ImageOps

    if float(np.asarray(image, dtype=np.float32).mean()) < 128:
        image = ImageOps.invert(image)
    angle = skew_angle(image)
    if abs(angle) >= SKEW_RANGE:
        # The best angle at the edge of the search is no measurement of a tilt: the true one may lie beyond
        # it, or the rows may not be text rows at all (a page photographed at an angle). Not turned (the human,
        # 2026-11-29, after S7's phone pages were all turned by the full 5 degrees; Entry 178).
        angle = 0.0
    if angle:
        image = image.rotate(angle, resample=Image.BICUBIC, fillcolor=255)
    return even_lighting(image), angle


def page_image(page, dpi: int):
    """A PIL image of one PyMuPDF page at `dpi`, in greyscale."""
    import pymupdf
    from PIL import Image

    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)


# ---------------------------------------------------------------------------- images (S7, Entry 173)
# PNG and JPEG attachments, and pictures embedded in Word files and in PDF pages that have text (screenshots,
# most of all). The same caps, timeout, confidence cut-off and "not read" listing as scanned pages; an image
# counts against the same OCR_MAX_PAGES a file as a page does.
NO_IMAGE_TEXT = "image has no readable text"
UNSUPPORTED_IMAGE = "unsupported image type"
IMAGE_TOO_LARGE = "image too large"
IMAGE_LIMIT = "page limit (images count with pages)"

READABLE_IMAGES = {"image/png": "PNG", "image/jpeg": "JPEG"}
# Smaller than this, an image is an icon, a bullet or a rule: skipped, and counted as skipped, not as unread.
MIN_IMAGE_SIDE = 16  # px, the shorter side
MIN_IMAGE_PIXELS = 10_000  # px, e.g. 100 x 100 or a one-line screenshot of 400 x 25
# The human's two cases for an image OCR could not use (2026-11-27, after S7 was measured; Entry 174):
# - no words detected at all (a graph, a layout): "image has no readable text", listed, verdicts unchanged;
# - words detected, every one below the confidence cut-off: "image could not be read clearly", listed, and in
#   S8 every Not found for that hand-in becomes Can't assess.
# An image with any word at or above the cut-off is read as text, flagged low if its mean is below it.
UNCLEAR_IMAGE = "image could not be read clearly"
# A screenshot is at screen resolution, and Tesseract misreads text that small: an image file under this on
# its longer side is read at twice its size (on a stand-in terminal screenshot, 40% of characters wrong at
# its own size, 6% at twice it; Entry 173). Never past OCR_MAX_PIXELS.
UPSCALE_BELOW = 2000
# An image file over OCR_MAX_PIXELS is scaled down to it, as a page is rendered at a lower dpi; one over twice
# that is refused before it is decoded (as a page needing less than OCR_MIN_DPI is).
MAX_IMAGE_PIXELS_IN = 2 * OCR_MAX_PIXELS
# On a page that has text, an image covering this much of the page is the page's own scan under its text
# layer, or a background: its text is already read, so it is not read again.
FULL_PAGE_SHARE = 0.7


class ImageRefused(ValueError):
    """An image not read, with the reason it is listed under."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def is_small(width: int, height: int) -> bool:
    return min(width, height) < MIN_IMAGE_SIDE or width * height < MIN_IMAGE_PIXELS


def fit_image(image):
    """An image file at the size it is read at: scaled down to OCR_MAX_PIXELS, or up for a small screenshot."""
    from PIL import Image

    w, h = image.size
    if w * h > OCR_MAX_PIXELS:
        s = (OCR_MAX_PIXELS / (w * h)) ** 0.5
        return image.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
    if max(w, h) < UPSCALE_BELOW and 4 * w * h <= OCR_MAX_PIXELS:
        return image.resize((2 * w, 2 * h), Image.LANCZOS)
    return image


def image_from_bytes(data: bytes):
    """A PNG or JPEG file as a greyscale image the right way up (its EXIF orientation applied), at the size it
    is read at. Raises ImageRefused: any other type, one too large, or one that cannot be decoded."""
    import io

    from PIL import Image, ImageOps

    try:
        image = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as err:
        raise ImageRefused(IMAGE_TOO_LARGE) from err
    except Exception as err:  # noqa: BLE001 - anything a student uploads
        raise ImageRefused(UNSUPPORTED_IMAGE if data[:12].find(b"ftyp") >= 0 else UNREADABLE) from err
    if image.format not in READABLE_IMAGES.values():
        raise ImageRefused(UNSUPPORTED_IMAGE)
    w, h = image.size
    if w * h > MAX_IMAGE_PIXELS_IN:
        raise ImageRefused(IMAGE_TOO_LARGE)  # before decoding a pixel of it
    try:
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
            rgba = image.convert("RGBA")
            ground = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            image = Image.alpha_composite(ground, rgba)  # a transparent screenshot reads on white, not black
        image = image.convert("L")
    except Exception as err:  # noqa: BLE001 - a truncated or malformed file
        raise ImageRefused(UNREADABLE) from err
    return fit_image(image)


def _page_target(document, n: int) -> dict:
    def load():
        page = document[n]
        dpi = render_dpi(page.rect.width, page.rect.height)
        if dpi is None:
            raise ImageRefused(TOO_LARGE if page.rect.width > 0 and page.rect.height > 0 else UNREADABLE)
        return page_image(page, dpi), dpi

    return {"at": {"page": n + 1}, "kind": "page", "load": load}


def _pdf_image(document, xref: int):
    """An image embedded in a PDF, at its own resolution and without the page's text over it."""
    import pymupdf
    from PIL import Image

    pix = pymupdf.Pixmap(document, xref)
    if pix.alpha:
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace is None or pix.colorspace.n != 1:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    if pix.width * pix.height > MAX_IMAGE_PIXELS_IN:
        raise ImageRefused(IMAGE_TOO_LARGE)
    return fit_image(Image.frombytes("L", (pix.width, pix.height), pix.samples)), None


def pdf_image_targets(document, skip: set[int] | list[int] = ()) -> tuple[list[dict], dict]:
    """The images to read on the PDF's pages that have text (pages in `skip`, 0-based, are read whole as
    scans). Each is numbered within its page. Also returns what was skipped: small, and full-page."""
    skip = set(skip)
    out: list[dict] = []
    skipped = {"small": 0, "full_page": 0}
    for n, page in enumerate(document):
        if n in skip:
            continue
        area = abs(page.rect)
        for i, info in enumerate(page.get_images(full=True), start=1):
            xref, w, h = info[0], info[2], info[3]
            if is_small(w, h):
                skipped["small"] += 1
                continue
            try:
                rects = page.get_image_rects(xref)
            except Exception:  # noqa: BLE001 - a malformed page; the image is listed when it fails to load
                rects = [page.rect]
            if not rects:
                continue  # in the file, but never drawn on the page
            if area and abs(rects[0] & page.rect) >= FULL_PAGE_SHARE * area:
                skipped["full_page"] += 1
                continue
            out.append({"at": {"image": i, "page": n + 1}, "kind": "image",
                        "load": lambda xref=xref: _pdf_image(document, xref)})
    return out, skipped


def _paragraph_text(p) -> str:
    return " ".join("".join(t.text or "" for t in p.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")).split())


def docx_image_refs(document) -> list[dict]:
    """Every picture in a Word file's body, in reading order: {image (1-based), block, rid, near}.

    `block` is the index of the top-level paragraph or table it sits in, among those extract._docx_blocks
    walks, so extraction can put its text with the section it sits in. `near` is the text of its own
    paragraph, or the nearest paragraph before it with text, cut to 60 characters. Pictures in headers,
    footers and text boxes outside the body's paragraphs are not walked."""
    from docx.oxml.ns import qn

    refs: list[dict] = []
    near = ""
    p_tag, tbl_tag = qn("w:p"), qn("w:tbl")
    block = -1
    for child in document.element.body.iterchildren():
        if child.tag not in (p_tag, tbl_tag):
            continue
        block += 1
        paragraphs = [child] if child.tag == p_tag else list(child.iter(p_tag))
        for p in paragraphs:
            text = _paragraph_text(p)
            for rid in p.xpath(".//a:blip/@r:embed"):
                where = text or near
                refs.append({"image": len(refs) + 1, "block": block, "rid": rid,
                             "near": (where[:57] + "...") if len(where) > 60 else where})
            if text:
                near = text
    return refs


def docx_image_targets(document) -> tuple[list[dict], dict]:
    """The pictures to read in a Word file, and how many were skipped as small."""
    import io

    from PIL import Image

    out: list[dict] = []
    skipped = {"small": 0, "full_page": 0}
    for ref in docx_image_refs(document):
        at = {"image": ref["image"], "near": ref["near"]}
        part = document.part.related_parts.get(ref["rid"])
        blob, ctype = (getattr(part, "blob", None), getattr(part, "content_type", "")) if part is not None else (None, "")
        if blob is None:
            out.append({"at": at, "kind": "image", "load": _refuse(UNREADABLE)})
            continue
        if ctype not in READABLE_IMAGES:
            out.append({"at": at, "kind": "image", "load": _refuse(UNSUPPORTED_IMAGE)})
            continue
        try:
            size = Image.open(io.BytesIO(blob)).size  # the header only
        except Exception:  # noqa: BLE001 - refused with a reason when it is loaded
            size = None
        if size and is_small(*size):
            skipped["small"] += 1
            continue
        out.append({"at": at, "kind": "image", "load": lambda blob=blob: (image_from_bytes(blob), None)})
    return out, skipped


def _refuse(reason: str):
    def load():
        raise ImageRefused(reason)
    return load


def ocr_pages(document, page_numbers: list[int], *, budget_s=None, max_pages=None, clock=time.monotonic,
              reader=read_image, images: list[dict] | None = None, skipped: dict | None = None) -> dict:
    """OCR the given pages (0-based) of a PyMuPDF document, and any image targets, within the limits.

    Returns {"version", "pages": [{page, text, confidence, low, words, dpi}], "images": [{image?, page?, near?,
    text, confidence, low, words}], "unread": [{page?, image?, near?, reason}], "skipped", "seconds"}; `page`
    is 1-based, as everywhere else in extraction."""
    targets = [_page_target(document, n) for n in page_numbers]
    if images:
        targets = sorted(targets + list(images), key=lambda t: (t["at"].get("page") or 0, t["at"].get("image") or 0))
    return read_targets(targets, budget_s=budget_s, max_pages=max_pages, clock=clock, reader=reader, skipped=skipped)


def read_targets(targets: list[dict], *, budget_s=None, max_pages=None, clock=time.monotonic, reader=read_image,
                 skipped: dict | None = None) -> dict:
    budget_s = OCR_DOC_BUDGET_S if budget_s is None else budget_s
    max_pages = OCR_MAX_PAGES if max_pages is None else max_pages
    started = clock()
    pages: list[dict] = []
    images: list[dict] = []
    unread: list[dict] = []

    def miss(t, reason):
        unread.append({**t["at"], "reason": reason})

    for t in targets[max_pages:]:
        miss(t, PAGE_LIMIT if t["kind"] == "page" else IMAGE_LIMIT)
    out_of_time = False
    for t in targets[:max_pages]:
        left = budget_s - (clock() - started)
        if out_of_time or left < MIN_PAGE_SECONDS:
            out_of_time = True
            miss(t, TIME_LIMIT)
            continue
        try:
            raw, dpi = t["load"]()
            image, angle = prepare(raw)
        except ImageRefused as err:
            miss(t, err.reason)
            continue
        except Exception as err:  # noqa: BLE001 - anything a student uploads; one page must not end the run
            log.warning("%s could not be rendered for OCR (%s)", t["at"], type(err).__name__)
            miss(t, UNREADABLE)
            continue
        # Rendering and preparing count against the budget too: Tesseract gets what is left after them.
        left = budget_s - (clock() - started)
        if left < MIN_PAGE_SECONDS:
            out_of_time = True
            miss(t, TIME_LIMIT)
            continue
        try:
            read = reader(image, left)
        except TimeoutError:
            out_of_time = True
            miss(t, TIME_LIMIT)
            continue
        except ValueError:
            miss(t, UNREADABLE)
            continue
        except Exception as err:  # noqa: BLE001 - a page that fails is listed as not read, never dropped with the job
            log.warning("%s could not be read by OCR (%s)", t["at"], type(err).__name__)
            miss(t, UNREADABLE)
            continue
        if t["kind"] == "page":
            if not read["words"]:
                # Nothing found: a blank page, or one too faint to read. Listed, never silently left out.
                miss(t, NO_TEXT)
                continue
            pages.append({**t["at"], "dpi": dpi, "deskew": angle, **read})
        else:
            confident = read.get("confident_words", read["words"] if not read["low"] else 0)
            if not read["words"]:
                miss(t, NO_IMAGE_TEXT)  # a graph, a layout, a photo: listed, never skipped silently
                continue
            if not confident:
                miss(t, UNCLEAR_IMAGE)  # words there, none read with confidence: S8 cannot claim absence
                continue
            images.append({**t["at"], "deskew": angle, **read})
    unread.sort(key=lambda u: (u.get("page") or 0, u.get("image") or 0))
    return {"version": OCR_VERSION, "pages": pages, "images": images, "unread": unread,
            "skipped": dict(skipped or {"small": 0, "full_page": 0}), "seconds": round(clock() - started, 2)}


def read_pdf(document, page_numbers: list[int], **kw) -> dict:
    """A PDF: its pages with no text layer read whole, and the images on its other pages."""
    images, skipped = pdf_image_targets(document, page_numbers)
    return ocr_pages(document, page_numbers, images=images, skipped=skipped, **kw)


def read_docx(document, **kw) -> dict:
    images, skipped = docx_image_targets(document)
    return read_targets(images, skipped=skipped, **kw)


def read_image_file(data: bytes, **kw) -> dict:
    """A PNG or JPEG attachment, as one page."""
    return read_targets([{"at": {"page": 1}, "kind": "image", "load": lambda: (image_from_bytes(data), None)}], **kw)


PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
OCR_TYPES = (PDF, DOCX, *READABLE_IMAGES)


def read_any(content_type: str, document, pages, **kw) -> dict:
    """What a file of this type needs read: `document` is the open PDF, the open Word file, or an image's bytes."""
    if content_type == DOCX:
        return read_docx(document, **kw)
    if content_type in READABLE_IMAGES:
        return read_image_file(document, **kw)
    return read_pdf(document, pages, **kw)
