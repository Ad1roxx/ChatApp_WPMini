"""Whether a rubric file has a table (criteria.has_table; BUILD_NOTES Entry 179): what the confirm screen's warning
rests on. Synthetic documents only; no calls."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from test_criteria_route import REPLY, Records, post, wire  # noqa: F401 - wire is a fixture

import criteria
import ocr

SET = Path(__file__).resolve().parent.parent / "eval" / "s8-set"
PDF, DOCX = "application/pdf", ocr.DOCX


def word(*, table=None, nested=False) -> bytes:
    d = Document()
    d.add_paragraph("Explains the design")
    if table is not None:
        t = d.add_table(rows=1, cols=2)
        if nested:
            t.cell(0, 0).add_table(rows=1, cols=1).cell(0, 0).text = table
        else:
            t.cell(0, 0).text = table
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def pdf(*, table: bool) -> bytes:
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((72, 60), "Explains the design")
    if table:
        for x in (72, 200, 330):
            p.draw_line((x, 100), (x, 160))
        for y in (100, 130, 160):
            p.draw_line((72, y), (330, y))
        for (x, y), t in {(80, 120): "Criteria", (210, 120): "Excellent", (80, 150): "Testing", (210, 150): "Unit tests"}.items():
            p.insert_text((x, y), t)
    return d.tobytes()


def test_a_pdf_with_a_table_has_one_and_one_without_does_not():
    assert criteria.has_table(pdf(table=True), PDF) is True
    assert criteria.has_table(pdf(table=False), PDF) is False


def test_a_word_file_with_a_table_has_one_a_nested_one_included_and_one_without_does_not():
    assert criteria.has_table(word(table="Testing"), DOCX) is True
    assert criteria.has_table(word(table="Testing", nested=True), DOCX) is True
    assert criteria.has_table(word(), DOCX) is False


def test_a_table_with_no_text_in_it_is_not_a_rubric_table():
    assert criteria.has_table(word(table=""), DOCX) is False


def test_no_bytes_another_type_or_a_file_that_cannot_be_opened_gives_no_warning(caplog):
    assert criteria.has_table(None, PDF) is False and criteria.has_table(b"", DOCX) is False
    assert criteria.has_table(pdf(table=True), "text/plain") is False
    assert criteria.has_table(b"not a zip", DOCX) is False
    assert "could not look for a table" in caplog.text, "never silent"


@pytest.mark.parametrize("path", sorted((SET / "files").glob("*/rubric.*")), ids=lambda p: p.parent.name)
def test_of_the_evaluation_rubrics_only_r8_and_r9_have_tables(path):
    kind = {".pdf": PDF, ".docx": DOCX}[path.suffix]
    assert criteria.has_table(path.read_bytes(), kind) is (path.parent.name in ("R8", "R9"))


@pytest.mark.parametrize("data, content_type, expected", [
    (word(table="Testing"), DOCX, True), (word(), DOCX, False),
], ids=["with a table", "without"])
def test_the_route_says_whether_the_rubric_has_a_table(wire, data, content_type, expected):  # noqa: F811
    client, _, _ = wire(REPLY, records=Records(data=data, content_type=content_type))
    res = post(client)
    assert res.status_code == 200 and res.json()["hasTable"] is expected
    assert json.loads(res.text)["criteria"], "the criteria are read as before"
