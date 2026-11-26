"""Documents to clean, section-structured text.

Ported from RAG-Project at commit `695795a` (`ingestion/extract.py`), adapted
from research papers to the things people actually attach to a mentorship:
assignment briefs, rubrics and student hand-ins.

## What was taken, and why each exists

Every cleanup below was written because of a defect observed in a real PDF, and
each one survives the port because the defect is not specific to papers:

- **Block filtering by words-per-line.** PyMuPDF returns a page as blocks.
  Body text comes back as one block whose lines hold eight to twelve words; the
  internals of a figure or a diagram come back with one or two words per line,
  because every label is its own line. Shape separates them far better than
  length does.
- **A composition filter for flattened tables.** A table row survives the
  shape test — it is long and dense — and is still useless once its column
  headers are gone. Prose is overwhelmingly alphabetic; a table row is mostly
  numeric. That is what distinguishes them.
- **The hyphenation vocabulary trick.** A hyphen at a line break is either
  soft (`representa-\\ntion`) or real (`task-\\nspecific`), and the characters
  on the page are identical. The document resolves it: if `representation`
  appears elsewhere unbroken the hyphen was soft, and if `task-specific`
  appears elsewhere intact it was real.
- **Unicode folding.** NFKC expands the ligatures PDF generators leave behind,
  so `ﬁne-tuned` becomes `fine-tuned`. To a tokenizer those are different
  strings, which quietly costs retrieval.
- **Page tracking.** Every section records the pages it spans, so a citation
  can name a location a person can actually turn to.

## What was deliberately NOT taken

- **The references-section cut.** RAG-Project drops everything from the
  `References` heading onward, because in a paper that section is lexically
  dense with query terms and informationally empty. A student hand-in has no
  references section, and a rubric certainly does not — porting the rule would
  silently delete real content from the end of somebody's work. Conflict C10 in
  `docs/AGENT_PLAN.md`.
- **Everything arXiv-specific:** the margin-stamp regex, the metadata contract,
  the on-disk paths, and a heading vocabulary built from paper structure.

## PDF headings

Three ways in: a known coursework word ("Requirements"), a number ("2.1
Query plans"), or the type size — a short line set clearly larger than the
document's body text (S2; BUILD_NOTES Entry 61). The first two came from
RAG-Project, whose papers number their sections; student reports often do not,
and an unnumbered "Method" used to vanish into one section called "Document".

## Word documents

`.docx` carries its own structure, so headings come from paragraph styles
rather than from the shape of a line, and tables are kept rather than dropped —
see the comment above `extract_docx` for why those two differ from the PDF
path. Both formats return the same shape, so chunking never asks which it is.

## Scanned documents

A PDF with no text layer yields no sections and says so, rather than throwing
or silently returning nothing. OCR is S7; this module only has to notice.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

import pymupdf  # AGPL; see the BUILD_NOTES entry for why that is acceptable here

import ocr as ocr_lib

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Block filtering
# --------------------------------------------------------------------------
MIN_WORDS_PER_LINE = 3.0
# Above this many words a block is prose whatever its line shape.
ALWAYS_KEEP_WORD_COUNT = 25
# Prose is mostly words; a flattened table row is mostly numbers.
MIN_ALPHABETIC_TOKEN_RATIO = 0.5
HAS_LETTER = re.compile(r"[A-Za-z]")

# --------------------------------------------------------------------------
# Heading detection
# --------------------------------------------------------------------------
NUMBERED_HEADING = re.compile(r"^(?P<number>\d+(?:\.\d+){0,3})\.?\s+(?P<title>[A-Z].{1,80})$")
LETTERED_HEADING = re.compile(r"^(?P<number>[A-Z](?:\.\d+){0,2})\s+(?P<title>[A-Z].{1,80})$")
# "2 Approach 6" is a contents line pointing at page 6, not a heading.
TOC_PAGE_NUMBER = re.compile(r"\s\d{1,3}$")

TITLE_CASE_STOPWORDS = {
    "a", "an", "the", "of", "and", "or", "for", "in", "on", "with", "to",
    "from", "by", "at", "as", "is", "are", "via", "over", "into",
}
MIN_TITLE_CASE_RATIO = 0.6
MAX_HEADING_WORDS = 10

# A heading is also recognised by how it LOOKS: a short block set noticeably
# larger than the document's body text. This is what a bolded, unnumbered
# "Method" in a student report actually is in the PDF, and the vocabulary and
# number rules above could never see it.
#
# The body size is the size most of the document's characters are set in,
# measured per document - an 11 pt report and a 12 pt one both work. 1.15 is
# 11 -> 12.65 pt, so a 12 pt subheading over 11 pt body is not enough on its
# own, and a 14 pt one is; Word's default Heading 1 and 2 (16 and 13 pt over
# 11) both clear it. Same-size bold headings are still invisible: weight alone
# marks too much body text - a bolded term, a lead-in - to trust.
HEADING_SIZE_RATIO = 1.15
MAX_HEADING_LINES = 2

# Unnumbered headings worth recognising in coursework, briefs and rubrics.
#
# The single generic words a results table uses as column headers — "model",
# "results", "method", "score", "total", "marks" — are deliberately absent,
# for the reason RAG-Project recorded: the risks are asymmetric. A missed
# heading merges one section into its neighbour and costs a little citation
# precision. A false heading corrupts the document's structure from that point
# on, and their corpus produced a 50,000-character phantom section exactly that
# way. Documents that section on those words almost always number them
# ("3 Results"), which the numbered pattern catches anyway.
UNNUMBERED_HEADINGS = {
    "abstract", "introduction", "overview", "summary", "background",
    "aims", "objectives", "requirements", "deliverables", "scope",
    "marking scheme", "marking criteria", "assessment criteria", "rubric",
    "instructions", "task", "tasks", "brief",
    "approach", "methodology", "implementation", "design",
    "testing", "evaluation", "analysis", "discussion", "limitations",
    "conclusion", "conclusions", "future work", "reflection",
    "references", "bibliography", "appendix", "acknowledgements",
    "acknowledgments", "notes",
}

WORD = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")
HYPHEN_LINEBREAK = re.compile(r"([A-Za-z]+)-\n([A-Za-z]+)")

# Fewer extractable characters than this across the whole document means there
# is no text layer worth having — a scan, a photograph, or a PDF of images.
MIN_TEXT_CHARS = 20


@dataclass
class Section:
    heading: str
    start_page: int
    end_page: int
    lines: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Text cleaning
# --------------------------------------------------------------------------
def normalise_unicode(text: str) -> str:
    """Fold typographic characters to plain equivalents."""
    text = unicodedata.normalize("NFKC", text)
    for source, target in {
        "‘": "'", "’": "'", "“": '"', "”": '"',
        "–": "-", "—": "-", "−": "-",
        " ": " ", "​": "",
    }.items():
        text = text.replace(source, target)
    return text


def build_hyphen_vocabularies(text: str) -> tuple[set[str], set[str]]:
    """Learn which word forms this document itself uses.

    Returns (plain, hyphenated): words seen unbroken, and compounds seen
    intact. These are the evidence `dehyphenate` consults.
    """
    plain: set[str] = set()
    hyphenated: set[str] = set()
    for line in text.split("\n"):
        # A trailing hyphenated fragment is the thing being interpreted, not
        # evidence about the vocabulary.
        line = re.sub(r"[A-Za-z]+-$", "", line.strip())
        for match in WORD.finditer(line):
            word = match.group(0).lower()
            (hyphenated if "-" in word else plain).add(word)
    return plain, hyphenated


def dehyphenate(text: str, plain: set[str], hyphenated: set[str]) -> str:
    """Resolve line-break hyphens using the document's own vocabulary."""

    def resolve(match: re.Match[str]) -> str:
        left, right = match.group(1), match.group(2)
        if (left + right).lower() in plain:
            return left + right
        if f"{left}-{right}".lower() in hyphenated:
            return f"{left}-{right}"
        # No evidence either way: soft hyphenation is far more common in
        # justified text, so joining is the better default.
        return left + right

    return HYPHEN_LINEBREAK.sub(resolve, text)


def flatten(text: str) -> str:
    """Line breaks inside a paragraph carry no meaning once hyphens are fixed."""
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------
# Structure detection
# --------------------------------------------------------------------------
def looks_like_title(title: str) -> bool:
    """True if `title` is capitalised like a heading rather than a sentence."""
    significant = [w for w in title.split() if w.lower() not in TITLE_CASE_STOPWORDS]
    if not significant:
        return False
    capitalised = sum(1 for word in significant if word[:1].isupper())
    return capitalised / len(significant) >= MIN_TITLE_CASE_RATIO


def heading_of(block_text: str) -> str | None:
    """The heading this block is, or None if it is body text."""
    candidate = flatten(normalise_unicode(block_text))
    if not candidate or len(candidate.split()) > MAX_HEADING_WORDS:
        return None

    stripped = candidate.rstrip(".").strip()
    if stripped.lower() in UNNUMBERED_HEADINGS:
        return stripped

    for pattern, needs_title_case in ((NUMBERED_HEADING, False), (LETTERED_HEADING, True)):
        match = pattern.match(stripped)
        if not match:
            continue
        title = match.group("title").strip()
        # Titles may contain periods ("4.2 SQuAD v1.1"), so the guards are a
        # sentence-ending period and a trailing page number.
        if title.endswith(".") or TOC_PAGE_NUMBER.search(title):
            return None
        if needs_title_case and not looks_like_title(title):
            return None
        return f"{match.group('number')} {title}"

    return None


def sized_heading(block_text: str, size: float | None, body: float | None) -> str | None:
    """The heading this block is by its type size, or None.

    Short, at most two lines, set at least HEADING_SIZE_RATIO times the body
    size, and not a sentence. A large pull quote ends in a full stop; a large
    paragraph has more than ten words. Both stay body text.
    """
    if size is None or body is None or size < body * HEADING_SIZE_RATIO:
        return None
    lines = [line for line in block_text.split("\n") if line.strip()]
    candidate = flatten(normalise_unicode(block_text))
    if not candidate or len(lines) > MAX_HEADING_LINES or len(candidate.split()) > MAX_HEADING_WORDS:
        return None
    if not HAS_LETTER.search(candidate) or candidate.endswith((".", ",", ";")):
        return None
    return candidate.rstrip(":").strip()


def is_content_block(block_text: str) -> bool:
    """Keep prose; drop figure internals, page numbers and flattened tables."""
    lines = [line for line in block_text.split("\n") if line.strip()]
    if not lines:
        return False
    words = block_text.split()
    if not words:
        return False

    # Composition first: it is the only test that catches a flattened table
    # row, which is long enough to pass every shape-based check below.
    alphabetic = sum(1 for word in words if HAS_LETTER.search(word))
    if alphabetic / len(words) < MIN_ALPHABETIC_TOKEN_RATIO:
        return False

    if len(words) >= ALWAYS_KEEP_WORD_COUNT:
        return True
    return len(words) / len(lines) >= MIN_WORDS_PER_LINE


# --------------------------------------------------------------------------
# What could not be read
# --------------------------------------------------------------------------
# Counted so the Copilot can say, when it summarises a file, that some of it
# was not read (S4 Step 4; BUILD_NOTES Entry 96). The counts are a separate
# pass over the document and never feed back into the sections: the text a
# chunk is built from is exactly what it was before they existed, which
# `eval/extract_identity.py` checks against every stored file.
#
# They are approximate on purpose, and nothing quotes them as exact. A dropped
# block is any text block the filters above refused that has at least this
# many words - a flattened table row, the labels of a diagram. A lone page
# number or a two-word caption is not something a reader would miss.
DROPPED_BLOCK_MIN_WORDS = 3


def _pdf_unread(document) -> dict:
    """Pages with no text layer, refused blocks of substance, and images."""
    pages_without_text = dropped_blocks = images = 0
    for page in document:
        if not page.get_text("text").strip():
            pages_without_text += 1
        images += len(page.get_images(full=True))
        for block in page.get_text("blocks"):
            if block[6] != 0:  # an image block; counted above
                continue
            text = block[4].strip()
            if len(text.split()) < DROPPED_BLOCK_MIN_WORDS or heading_of(text) is not None:
                continue
            if not is_content_block(text):
                dropped_blocks += 1
    return {"pages_without_text": pages_without_text, "dropped_blocks": dropped_blocks, "images": images}


def _docx_unread(document) -> dict:
    """Only what is not in the index: tables whose text is dropped, and pictures.

    An ordinary table is read - each row becomes a "cell | cell" line - so it
    does not count. A table inside a cell is different: `_table_text` reads a
    cell's own paragraphs (python-docx's `cell.text`), so a nested table's text
    never reaches a section. It counts if it has any text to lose; an empty
    one loses nothing.
    """
    body = document.element.body
    nested = body.xpath(".//w:tc//w:tbl")
    return {
        "dropped_tables": sum(1 for t in nested if any(s.strip() for s in t.xpath(".//w:t/text()"))),
        "images": len(body.xpath(".//w:drawing | .//w:pict")),
    }


def has_unread(unread: dict | None) -> bool:
    """True if any count says something in the file was not read."""
    return any(value for value in (unread or {}).values())


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------
def _read_pages(document) -> tuple[list[list[tuple[str, float | None]]], float | None]:
    """Every page's text blocks with the smallest type size in each, and the
    document's body size.

    The smallest, so a block mixing a large drop capital or a large first word
    with body text reads as body text. The body size is the size most of the
    document's characters are set in, to the nearest 0.5 pt. Text and sizes
    come from ONE text page, which is what keeps PyMuPDF's block numbers the
    same in both views.
    """
    pages = []
    weight: dict[float, int] = {}
    for page in document:
        textpage = page.get_textpage()
        sizes: dict[int, float] = {}
        for block in page.get_text("dict", textpage=textpage)["blocks"]:
            spans = [s for line in block.get("lines", []) for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            sizes[block["number"]] = min(s["size"] for s in spans)
            for span in spans:
                rounded = round(span["size"] * 2) / 2
                weight[rounded] = weight.get(rounded, 0) + len(span["text"].strip())
        pages.append(
            [(block[4].strip(), sizes.get(block[5])) for block in page.get_text("blocks", textpage=textpage)]
        )
    return pages, (max(weight, key=weight.get) if weight else None)


def _collect_sections(document) -> tuple[list[Section], str]:
    """Walk the document page by page, splitting blocks into sections.

    Also returns the raw text, which de-hyphenation needs in order to learn the
    document's vocabulary before any cleaning happens.

    Unlike the original, nothing stops collection early: there is no
    references-section cut (C10).
    """
    sections: list[Section] = []
    current: Section | None = None
    raw_parts: list[str] = []
    pages, body = _read_pages(document)

    for page_number, blocks in enumerate(pages, start=1):
        for block_text, size in blocks:
            if not block_text:
                continue

            heading = heading_of(block_text) or sized_heading(block_text, size, body)
            if heading is not None:
                current = Section(heading=heading, start_page=page_number, end_page=page_number)
                sections.append(current)
                continue

            if not is_content_block(block_text):
                continue

            if current is None:
                # Text before any heading is still the document's own content
                # here — a brief often opens with a paragraph. A paper's title
                # block was discardable; this is not.
                current = Section(heading="Document", start_page=page_number, end_page=page_number)
                sections.append(current)

            current.lines.append(block_text)
            current.end_page = page_number
            raw_parts.append(block_text)

    return sections, "\n".join(raw_parts)


def pages_without_text(document) -> list[int]:
    """The 0-based pages with no text layer: the only pages OCR reads (S7)."""
    return [n for n, page in enumerate(document) if not page.get_text("text").strip()]


def ocr_sections(result: dict) -> list[dict]:
    """One section per page read by OCR, each carrying its confidence (S7). Never a heading:
    a scan has no structure that says which line is one."""
    out = []
    for p in result["pages"]:
        body = flatten(normalise_unicode(p["text"]))
        if body:
            out.append({"index": 0, "heading": None, "start_page": p["page"], "end_page": p["page"], "text": body,
                        "ocr": {"confidence": p["confidence"], "low": p["low"]}})
    return out


def image_ocr(read: dict) -> dict:
    """What a section read from an image carries: its confidence, and where the image sits (Entry 173)."""
    return {"confidence": read["confidence"], "low": read["low"], "source": "image",
            **{k: read[k] for k in ("image", "near") if read.get(k)}}


def image_sections(result: dict) -> list[dict]:
    """One section per image of a PDF (or image file) read by OCR, on the image's page."""
    out = []
    for r in result.get("images") or []:
        body = flatten(normalise_unicode(r["text"]))
        if body:
            out.append({"index": 0, "heading": None, "start_page": r.get("page"), "end_page": r.get("page"),
                        "text": body, "ocr": image_ocr(r)})
    return out


def _with_ocr(sections: list[dict], result: dict) -> list[dict]:
    # A stable sort: on a page with text, the page's own text comes first, then its images in order.
    merged = sorted(sections + ocr_sections(result) + image_sections(result), key=lambda s: (s.get("start_page") or 0))
    return [dict(s, index=i) for i, s in enumerate(merged)]


def _unread_after_ocr(unread: dict, result: dict, images_on_read_pages: int) -> dict:
    """What is still unread once OCR has run: pages and images it could not read, each listed with why.
    Images it read, images with no readable text, and icons it skipped are no longer counted as unread."""
    page_misses = [u for u in result["unread"] if "image" not in u and u.get("reason") != ocr_lib.NO_IMAGE_TEXT]
    looked_at = (len(result.get("images") or [])
                 + sum(1 for u in result["unread"] if u.get("reason") == ocr_lib.NO_IMAGE_TEXT)
                 + sum((result.get("skipped") or {}).values()))
    out = dict(unread, images=max(0, unread.get("images", 0) - images_on_read_pages - looked_at),
               ocr_unread=result["unread"])
    if "pages_without_text" in unread:
        out["pages_without_text"] = len(page_misses)
    return out


def extract_pdf(data: bytes, *, filename: str = "document.pdf", ocr=None) -> dict:
    """Extract sections from PDF bytes.

    Bytes rather than a path because attachments live in GridFS, not on disk.

    Returns `{filename, kind, page_count, needs_ocr, reason, sections, unread}`
    where each section is `{index, heading, start_page, end_page, text}` and
    `unread` counts what was not read (`_pdf_unread`).

    S7: `ocr(document, pages)` reads the pages with no text layer and returns ocr.ocr_pages's
    result, or None when that is not ready yet (it runs off the sync path). Without `ocr`, a
    scan is reported as needing OCR, as before. A page OCR read becomes its own section with
    its confidence; one it could not read is listed in `unread["ocr_unread"]` with the reason.
    """
    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        page_count = document.page_count
        sections, raw_text = _collect_sections(document)
        unread = _pdf_unread(document)
        missing = pages_without_text(document) if ocr else []
        # S7: OCR is asked for when there are pages with no text layer, or images worth reading on the others.
        targets, skipped = ocr_lib.pdf_image_targets(document, missing) if ocr else ([], {})
        wants = bool(ocr) and bool(missing or targets)
        result = ocr(document, missing) if wants else None
        if ocr and not wants and sum(skipped.values()):
            # Only icons and full-page images: OCR has nothing to read, and they are not unread either.
            unread = dict(unread, images=max(0, unread["images"] - sum(skipped.values())))
        ocr_read = 0
        if result is not None:
            # What is still unread after OCR: the pages it could not read, listed with why, and
            # not the page images it did read (a scanned page is one image).
            read = [p["page"] for p in result["pages"]]
            ocr_read = len(read) + len(result.get("images") or [])
            unread = _unread_after_ocr(unread, result, sum(len(document[n - 1].get_images(full=True)) for n in read))

        if len(raw_text.strip()) < MIN_TEXT_CHARS and result is not None:
            # A scan, read by OCR (S7). Nothing of the text layer is worth keeping.
            return {
                "filename": filename,
                "kind": "pdf",
                "page_count": page_count,
                "needs_ocr": False,
                "reason": "" if (result["pages"] or result.get("images")) else "OCR read no page: " + ", ".join(sorted({u["reason"] for u in result["unread"]})),
                "sections": _with_ocr([], result),
                "unread": unread,
                "ocr_read": ocr_read,
            }

        if len(raw_text.strip()) < MIN_TEXT_CHARS:
            # A scan, a photograph, or a PDF of images. Not an error, and not
            # something to paper over with an empty string downstream.
            log.warning(
                "%s: no extractable text - needs OCR (S7); %d page(s)",
                filename,
                page_count,
            )
            return {
                "filename": filename,
                "kind": "pdf",
                "page_count": page_count,
                "needs_ocr": True,
                "reason": "no extractable text - needs OCR (S7)" if ocr is None else "no extractable text - waiting for OCR",
                "sections": [],
                "unread": unread,
            }

        plain_vocab, hyphen_vocab = build_hyphen_vocabularies(normalise_unicode(raw_text))

        cleaned: list[dict] = []
        for index, section in enumerate(sections):
            body = normalise_unicode("\n".join(section.lines))
            body = dehyphenate(body, plain_vocab, hyphen_vocab)
            body = flatten(body)
            if not body:
                # A heading whose body did not survive filtering — a
                # figure-only subsection, say.
                continue
            cleaned.append(
                {
                    "index": len(cleaned),
                    "heading": section.heading,
                    "start_page": section.start_page,
                    "end_page": section.end_page,
                    "text": body,
                }
            )

        return {
            "filename": filename,
            "kind": "pdf",
            "page_count": page_count,
            "needs_ocr": wants and result is None,
            "reason": "",
            # A born-digital document with some scanned pages: those pages, read, in page order.
            "sections": _with_ocr(cleaned, result) if result is not None else cleaned,
            "unread": unread,
            "ocr_read": ocr_read,
        }
    finally:
        document.close()


# --------------------------------------------------------------------------
# Word documents
# --------------------------------------------------------------------------
# Two deliberate differences from the PDF path.
#
# Headings come from STYLES. A .docx says "this paragraph is Heading 2"; there
# is no need to infer it from capitalisation. The PDF heuristics stay as a
# fallback, because a heading typed as ordinary bold text is common in
# student work and still reads as a heading.
#
# Tables are KEPT, which is the opposite of the PDF rule. A PDF table arrives
# flattened — "T5-Small 2.08E+00 60 1,000" — with its column headers lost, so
# the numbers mean nothing and the composition filter drops it. A .docx table
# still has cells, so a row renders as "Criterion | Marks | Evidence" and stays
# readable. Rubrics are routinely written as tables, and S8 has to read them;
# dropping them here would make that sprint impossible later.
#
# De-hyphenation is not applied: line-break hyphens are an artefact of PDF
# layout, and Word text has no such breaks to repair.
DOCX_HEADING_STYLES = ("heading", "title", "subtitle")


def _docx_blocks(document):
    """Yield paragraphs and tables in document order.

    `document.paragraphs` silently omits tables and `document.tables` loses
    where they sat, so neither alone preserves the order a reader depends on.
    Walking the body element keeps it.
    """
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


def _is_styled_heading(paragraph) -> bool:
    style = (getattr(paragraph.style, "name", "") or "").strip().lower()
    return style.startswith(DOCX_HEADING_STYLES)


def _table_text(table) -> str:
    """One line per row, cells separated by a pipe, empty rows dropped."""
    rows = []
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def extract_docx(data: bytes, *, filename: str = "document.docx", ocr=None) -> dict:
    """Extract sections from .docx bytes, in the same shape as `extract_pdf`.

    Word has no pages until it is rendered, so `start_page` and `end_page` are
    None here. A citation into a .docx names its section instead, which is why
    both formats carry a heading.

    S7 (Entry 173): `ocr(document, None)` reads the pictures in the file (ocr.read_docx), or returns
    None while that is not ready. Each picture's text becomes its own section, right after the section
    it sits in and under that section's heading, carrying its number and nearest paragraph. Without
    `ocr`, nothing changes from before S7.
    """
    import io as _io

    from docx import Document

    document = Document(_io.BytesIO(data))

    sections: list[dict] = []
    current: dict | None = None

    def start(heading: str) -> None:
        nonlocal current
        current = {
            "index": len(sections),
            "heading": heading,
            "start_page": None,
            "end_page": None,
            "parts": [],
        }
        sections.append(current)

    section_at: list[dict | None] = []  # the section current after each block of _docx_blocks
    for block in _docx_blocks(document):
        section_at.append(current)
        if hasattr(block, "rows"):  # a table
            text = _table_text(block)
            if not text:
                continue
            if current is None:
                start("Document")
            current["parts"].append(text)
            continue

        text = normalise_unicode(block.text).strip()
        if not text:
            continue

        if _is_styled_heading(block):
            start(flatten(text))
            continue

        # A heading typed as ordinary text still reads as one.
        inferred = heading_of(text)
        if inferred is not None:
            start(inferred)
            continue

        if current is None:
            # Text before any heading is content, exactly as in the PDF path.
            start("Document")
        current["parts"].append(text)

    section_at.append(current)
    section_at = section_at[1:]  # entry i: the section current once block i was read

    refs = ocr_lib.docx_image_refs(document) if ocr else []
    result = ocr(document, None) if refs else None
    by_owner: dict[int, list[dict]] = {}
    if result is not None:
        block_of = {r["image"]: r["block"] for r in refs}
        for read in result.get("images") or []:
            owner = section_at[block_of[read["image"]]] if read.get("image") in block_of else None
            by_owner.setdefault(id(owner) if owner is not None else 0, []).append(read)

    def image_parts(owner) -> list[dict]:
        out = []
        for read in by_owner.get(id(owner) if owner is not None else 0, []):
            body = normalise_unicode(read["text"]).strip()
            if body:
                out.append({"heading": owner["heading"] if owner is not None else "Document", "text": body,
                            "ocr": image_ocr(read)})
        return out

    ordered: list[dict] = image_parts(None)
    for section in sections:
        if section["parts"]:
            # Paragraph breaks are kept: they are real structure in Word, and
            # the sentence splitter treats them as whitespace anyway.
            ordered.append({"heading": section["heading"], "text": "\n\n".join(section["parts"])})
        ordered += image_parts(section)
    cleaned = [{"index": index, "heading": s["heading"], "start_page": None, "end_page": None, "text": s["text"],
                **({"ocr": s["ocr"]} if "ocr" in s else {})} for index, s in enumerate(ordered)]

    if not cleaned:
        log.warning("%s: no text found in the document", filename)

    unread = _docx_unread(document)
    if result is not None:
        unread = _unread_after_ocr(unread, result, 0)
    return {
        "filename": filename,
        "kind": "docx",
        "page_count": None,
        "needs_ocr": bool(refs) and result is None,
        "reason": "" if cleaned else "no text found",
        "sections": cleaned,
        "unread": unread,
        **({"ocr_read": len(result.get("images") or [])} if result is not None else {}),
    }


# --------------------------------------------------------------------------
# Image files (S7, Entry 173)
# --------------------------------------------------------------------------
def extract_image(data: bytes, *, filename: str = "image", ocr=None) -> dict:
    """A PNG or JPEG attachment, read by OCR as one page (ocr.read_image_file): `ocr(data, None)` returns
    the result, or None while it is not ready. With no OCR, it is reported as needing it, as a scan is."""
    base = {"filename": filename, "kind": "image", "page_count": 1}
    if ocr is None:
        return {**base, "needs_ocr": True, "reason": "an image - needs OCR (S7)", "sections": [], "unread": {"images": 1}}
    result = ocr(data, None)
    if result is None:
        return {**base, "needs_ocr": True, "reason": "an image - waiting for OCR", "sections": [],
                "unread": {"images": 1}}
    sections = [dict(s, index=i) for i, s in enumerate(image_sections(result))]
    return {**base, "needs_ocr": False,
            "reason": "" if sections else "OCR read nothing: " + ", ".join(sorted({u["reason"] for u in result["unread"]})),
            "sections": sections, "unread": _unread_after_ocr({"images": 1}, result, 0),
            "ocr_read": len(result.get("images") or [])}
