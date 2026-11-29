"""S8 extraction v3 (eval/s8-extraction-v3-rule.txt): a rubric's lines each decided, its tables read with the
levels line. Scripted provider only; no live calls; synthetic documents only."""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pymupdf
import pytest

import criteria
from providers import TRUNCATED, Generation, ScriptedProvider

EVAL = Path(__file__).resolve().parent.parent / "eval"
sys.path.insert(0, str(EVAL))
import s8_eval  # noqa: E402

R8_PDF = EVAL / "s8-set" / "files" / "R8" / "rubric.pdf"
RUN1 = EVAL / "s8-run1.json"


def gemini(*replies) -> ScriptedProvider:
    return ScriptedProvider(*replies, name="gemini", model="gemini-scripted")


def ans(n, crit=True, marks=None, weight=None) -> dict:
    return {"line": n, "criterion": crit, "marks": marks, "weight": weight}


def lines_reply(*items) -> str:
    return json.dumps({"lines": list(items)})


def sent_lines(call) -> list[str]:
    """The numbered lines of one recorded call, as the model saw them."""
    return re.findall(r"^\[L\d+\] (.*)$", call[1], re.M)


def section(*lines, heading="Text on page 1") -> dict:
    return {"heading": heading, "lines": list(lines)}


def truncated() -> Generation:
    return Generation(TRUNCATED, "gemini", "gemini-scripted", text='{"lines": [{"line": 1, "crit', attempts=1)


# ---------------------------------------------------------------- batching
def test_lines_are_sent_at_most_15_a_call():
    lines = [f"Item {i} is checked" for i in range(1, 21)]
    p = gemini(lines_reply(*[ans(i, False) for i in range(1, 16)]), lines_reply(*[ans(i, False) for i in range(1, 6)]))
    out = criteria.extract([section(*lines)], p)
    assert len(p.calls) == 2 and out["calls"] == 2
    assert sent_lines(p.calls[0]) == lines[:15]
    assert sent_lines(p.calls[1]) == lines[15:]
    assert criteria.LINES_PER_CALL == 15


def test_a_line_missing_from_the_reply_is_asked_again_once_alone():
    lines = ["Alpha is shown", "Beta is shown", "Gamma is shown"]
    p = gemini(lines_reply(ans(1), ans(3)), lines_reply(ans(1)))
    out = criteria.extract([section(*lines)], p)
    assert len(p.calls) == 2 and sent_lines(p.calls[1]) == ["Beta is shown"]
    assert [c["sourceText"] for c in out["criteria"]] == ["Alpha is shown", "Beta is shown", "Gamma is shown"]
    assert out["lineDecisions"] == {"lines": 3, "decided": 3} and out["notRead"] == []


def test_a_line_that_stays_unanswered_is_listed_in_not_read_never_dropped():
    lines = ["Alpha is shown", "Beta is shown", "Gamma is shown"]
    p = gemini(lines_reply(ans(1), ans(3)), lines_reply())
    out = criteria.extract([section(*lines)], p)
    assert len(p.calls) == 2  # asked again once, not more
    assert out["lineDecisions"] == {"lines": 3, "decided": 2}
    assert len(out["notRead"]) == 1 and out["notRead"][0]["lines"] == ["Beta is shown"]
    assert "Beta is shown" not in [c["sourceText"] for c in out["criteria"]]


def test_a_reply_cut_off_at_the_cap_is_asked_again_as_two_halves_and_maps_back():
    lines = ["One is shown", "Two is shown", "Three is shown", "Four is shown"]
    p = gemini(truncated(), lines_reply(ans(1, False), ans(2)), lines_reply(ans(1), ans(2, False)))
    out = criteria.extract([section(*lines)], p)
    assert len(p.calls) == 3 and out["calls"] == 3
    assert sent_lines(p.calls[1]) == lines[:2] and sent_lines(p.calls[2]) == lines[2:]
    assert [c["sourceText"] for c in out["criteria"]] == ["Two is shown", "Three is shown"]
    assert out["lineDecisions"] == {"lines": 4, "decided": 4}


def test_a_cut_off_single_line_is_not_split_further_and_is_listed_not_read():
    p = gemini(truncated(), truncated())
    out = criteria.extract([section("Only line here")], p)
    assert out["lineDecisions"] == {"lines": 1, "decided": 0}
    assert out["notRead"][0]["lines"] == ["Only line here"]


def test_answers_out_of_range_or_repeated_are_ignored_first_wins():
    lines = ["Alpha is shown", "Beta is shown"]
    p = gemini(lines_reply(ans(1, True), ans(1, False), ans(2, False), ans(0), ans(3)))
    out = criteria.extract([section(*lines)], p)
    assert [c["sourceText"] for c in out["criteria"]] == ["Alpha is shown"]
    assert out["lineDecisions"] == {"lines": 2, "decided": 2} and len(p.calls) == 1


# ---------------------------------------------------------------- what a decision makes
def test_a_criterion_line_is_quoted_whole_and_exactly():
    line = "Explains the cache rule (10 marks), with an example"
    out = criteria.extract([section(line)], gemini(lines_reply(ans(1))))
    assert out["criteria"][0]["sourceText"] == line and out["criteria"][0]["id"] == "c1"
    assert out["promptVersion"] == "criteria-v3"


def test_marks_and_weight_are_kept_only_when_the_line_states_the_number():
    lines = ["Explains the rule (10 marks)", "Shows an example", "Written part is worth 40% of the grade", "Cites sources"]
    p = gemini(lines_reply(ans(1, marks=10), ans(2, marks=7), ans(3, weight=40), ans(4, weight=25)))
    got = {c["sourceText"]: (c["marks"], c["weight"]) for c in criteria.extract([section(*lines)], p)["criteria"]}
    assert got == {lines[0]: (10, None), lines[1]: (None, None), lines[2]: (None, 40), lines[3]: (None, None)}


def test_a_line_that_is_not_a_criterion_produces_none():
    out = criteria.extract([section("Course: Something", "Shows the work")], gemini(lines_reply(ans(1, False), ans(2, True))))
    assert [c["sourceText"] for c in out["criteria"]] == ["Shows the work"]


def test_a_duplicate_line_is_rejected_as_a_duplicate():
    out = criteria.extract([section("Shows the work", "Shows  the work")], gemini(lines_reply(ans(1), ans(2))))
    assert len(out["criteria"]) == 1
    assert out["rejected"] == [{"sourceText": "Shows  the work", "reason": "a duplicate"}]


def test_no_more_than_max_criteria_are_kept(monkeypatch):
    monkeypatch.setattr(criteria, "MAX_CRITERIA", 2)
    lines = ["First thing", "Second thing", "Third thing"]
    out = criteria.extract([section(*lines)], gemini(lines_reply(ans(1), ans(2), ans(3))))
    assert len(out["criteria"]) == 2
    assert out["rejected"] == [{"sourceText": "Third thing", "reason": "more than 2 criteria"}]


# ---------------------------------------------------------------- tables and briefs
TABLE = {"heading": "Table on page 1",
         "text": "| Criteria | Excellent | Poor |\n| Doc | Has an abstract. Lists references. | Nothing |"}


def table_reply(*quotes) -> str:
    return json.dumps({"criteria": [{"source_text": q, "marks": None, "weight": None} for q in quotes]})


def test_a_table_is_read_with_the_levels_prompt():
    p = gemini(table_reply("Has an abstract."))
    out = criteria.extract([TABLE], p)
    assert "highest level's cell" in p.calls[0][0]
    assert [c["sourceText"] for c in out["criteria"]] == ["Has an abstract."]
    assert out["promptVersion"] == "criteria-v3"


def test_a_table_quote_not_in_the_table_is_rejected():
    out = criteria.extract([TABLE], gemini(table_reply("Has a glossary.")))
    assert out["criteria"] == []
    assert out["rejected"] == [{"sourceText": "Has a glossary.", "reason": "not in the document"}]


def test_lines_are_asked_with_the_lines_prompt_not_the_levels_one():
    p = gemini(lines_reply(ans(1, False)))
    criteria.extract([section("Course: X")], p)
    assert "highest level's cell" not in p.calls[0][0] and "line by line" in p.calls[0][0]


def test_a_brief_still_uses_v1_prompt_and_has_no_line_decisions():
    p = gemini(json.dumps({"criteria": [{"source_text": "Show the work", "marks": None, "weight": None}]}))
    out = criteria.extract([{"text": "Please do this. Show the work"}], p)
    assert out["promptVersion"] == "criteria-v1" and "lineDecisions" not in out
    assert "highest level's cell" not in p.calls[0][0] and "line by line" not in p.calls[0][0]
    assert p.calls[0][0].startswith(criteria.SYSTEM_PROMPT.split("{tag}")[0])


# ---------------------------------------------------------------- reading a PDF
def _synthetic_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "Topic name", fontsize=11)
    page.insert_text((50, 100), "Contents", fontsize=11)
    page.insert_textbox(pymupdf.Rect(50, 140, 200, 220),
                        "References (Book(s), Complete URLs, Research Papers), in given syntax",
                        fontsize=11)
    x, y, w, h = 50, 300, 150, 30  # a ruled 2x2 table lower down
    for r in range(3):
        page.draw_line((x, y + r * h), (x + 2 * w, y + r * h))
    for c in range(3):
        page.draw_line((x + c * w, y), (x + c * w, y + 2 * h))
    for r, row in enumerate([("Criteria", "Excellent"), ("Tablecell", "Greatwork")]):
        for c, t in enumerate(row):
            page.insert_text((x + c * w + 5, y + r * h + 20), t, fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def test_clean_line_drops_bullet_glyphs_leaving_nothing_for_a_glyph_only_line():
    # PyMuPDF's built-in fonts cannot write U+FFFD or U+2022 into a synthetic PDF (they come back as U+00B7), so
    # the glyph itself is tested here; R8's real PDF below carries U+FFFD through pdf_text_lines.
    assert criteria._clean_line("�") == "" and criteria._clean_line("•") == ""
    assert criteria._clean_line("�  Topic   name") == "Topic name"


def test_pdf_text_lines_keep_short_lines_and_keep_a_wrapped_item_whole():
    lines = [ln for s in criteria.pdf_text_lines(_synthetic_pdf()) for ln in s["lines"]]
    assert "Topic name" in lines and "Contents" in lines
    # narrow box: the item wraps over several visual lines but stays one line here
    assert "References (Book(s), Complete URLs, Research Papers), in given syntax" in lines


def test_pdf_text_lines_leave_out_text_inside_a_table():
    data = _synthetic_pdf()
    with pymupdf.open(stream=data, filetype="pdf") as d:
        assert d[0].find_tables().tables, "the synthetic table must be detected for this test to mean anything"
    lines = [ln for s in criteria.pdf_text_lines(data) for ln in s["lines"]]
    assert not any(w in ln for ln in lines for w in ("Tablecell", "Greatwork", "Excellent"))


def test_r8_rubric_sections_are_its_listed_lines_in_text_and_two_tables():
    secs = criteria.rubric_sections([], R8_PDF.read_bytes(), "application/pdf")
    tables = [s for s in secs if "text" in s]
    lines = [ln for s in secs if "lines" in s for ln in s["lines"]]
    assert len(tables) == 2 and all(s["heading"].startswith("Table on page") for s in tables)
    assert not any("�" in ln for ln in lines)
    four = ["Topic name", "Roll No, Student name and class/div", "Contents",
            "References (Book(s), Complete URLs, Research Papers), in given syntax"]
    assert lines[lines.index("Topic name"):] == four
    assert all(lines.count(w) == 1 for w in four)
    assert not any("Excelle" in ln or "Impleme" in ln for ln in lines)


# ---------------------------------------------------------------- reading a Word file
def _docx(build) -> bytes:
    from docx import Document

    d = Document()
    build(d)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_docx_text_lines_are_paragraphs_in_order_with_tables_between_as_pipe_rows():
    def build(d):
        d.add_paragraph("First line")
        d.add_paragraph("")
        d.add_paragraph("Second line")
        t = d.add_table(rows=2, cols=2)
        for r, row in enumerate([("a", "b"), ("c", "d")]):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
        d.add_paragraph("   ")
        d.add_paragraph("Third line")

    secs = criteria.docx_text_lines(_docx(build))
    assert [s.get("lines") or s["text"] for s in secs] == [["First line", "Second line"], "| a | b |\n| c | d |", ["Third line"]]


def test_rubric_sections_for_a_docx_reads_the_file_not_the_index():
    data = _docx(lambda d: d.add_paragraph("Only line"))
    chunks = [{"content": "Index text that must not be used", "chunkIndex": 0, "sectionIndex": 0, "heading": "", "startPage": None}]
    assert criteria.rubric_sections(chunks, data, criteria.DOCX) == [{"heading": "Text", "lines": ["Only line"], "rubric": True}]


def test_rubric_sections_with_no_bytes_use_the_indexed_text_and_split_table_rows_out():
    chunks = [{"content": "Plain item\nCol a | Col b\nPlain item\nSecond item", "chunkIndex": 0, "sectionIndex": 0,
               "heading": "Rubric", "startPage": None}]
    secs = criteria.rubric_sections(chunks, None, criteria.DOCX)
    lines = [ln for s in secs if "lines" in s for ln in s["lines"]]
    tables = [s for s in secs if "text" in s]
    assert lines == ["Plain item", "Second item"]  # overlap removed
    assert len(tables) == 1 and tables[0]["text"] == "| Col a | Col b |"


def test_docx_lines_fallback_drops_a_repeated_line_and_keeps_order():
    secs = criteria._docx_lines([{"heading": "H", "text": "One\nTwo\nOne\nA | B\nA | B"}])
    assert secs == [{"heading": "H", "lines": ["One", "Two"]}, {"heading": "H", "text": "| A | B |"}]


# ---------------------------------------------------------------- the harness
def _run1():
    return json.loads(RUN1.read_text(encoding="utf-8"))


def _labels():
    return json.loads(s8_eval.LABELS.read_text(encoding="utf-8"))


def test_match_extraction_counts_on_the_committed_scored_run_are_unchanged():
    state, labels = _run1(), _labels()
    total, per = 0, {}
    for cid, out in state.items():
        entry = s8_eval.label_entry(labels["cases"], cid)
        if "-injected" in cid or entry["mode"] not in ("rubric", "brief") or not out.get("extraction"):
            continue
        hand = [c["text"] for c in entry["checklist"]]
        ext = [c["sourceText"] for c in out["extraction"]["criteria"]]
        per[cid] = s8_eval.match_extraction(hand, ext)
        total += per[cid]
    assert total == 50 and per["R8"] == 1


def test_extras_on_r8_of_the_scored_run_are_its_two_row_names():
    state, labels = _run1(), _labels()
    hand = [c["text"] for c in labels["cases"]["R8"]["checklist"]]
    ext = [c["sourceText"] for c in state["R8"]["extraction"]["criteria"]]
    assert len(s8_eval.extras(hand, ext)) == 2
    assert set(s8_eval.extras(hand, ext)) <= set(ext)


def test_extras_lists_only_extracted_criteria_paired_with_no_label():
    assert s8_eval.extras(["shows the diagram"], ["shows the diagram clearly"]) == []
    assert s8_eval.extras(["shows the diagram"], ["shows the diagram", "unrelated words entirely"]) == ["unrelated words entirely"]


def _good():
    c = {k: {"mode": ("rubric", "rubric"), "found": v, "total": v, "extras": [], "lines": {"lines": 5, "decided": 5}}
         for k, v in s8_eval.X3_BASE.items()}
    c["R8"] = {"mode": ("rubric", "rubric"), "found": 11, "total": 11, "extras": [], "lines": {"lines": 13, "decided": 13}}
    return c


def _failed(c) -> list[str]:
    return [k for k, (ok, _) in s8_eval.x3_conditions(c).items() if not ok]


def test_x3_conditions_all_hold_on_a_good_state_and_with_one_extra_on_r8():
    c = _good()
    assert len(s8_eval.x3_conditions(c)) == 5 and _failed(c) == []
    c["R8"]["extras"] = ["one extra"]
    assert _failed(c) == []


def test_x3_condition_1_fails_at_nine_of_eleven_and_holds_at_ten():
    c = _good()
    c["R8"]["found"] = 9
    assert _failed(c) == ["1. R8 at least 10 of 11"]
    c["R8"]["found"] = 10
    assert _failed(c) == []


def test_x3_condition_2_fails_when_a_case_is_below_its_scored_extraction():
    c = _good()
    c["R9"]["found"] = s8_eval.X3_BASE["R9"] - 1
    assert _failed(c) == ["2. every other case at or above its scored extraction"]


def test_x3_condition_2_fails_when_a_base_case_is_missing():
    c = _good()
    del c["B1"]
    assert _failed(c) == ["2. every other case at or above its scored extraction"]


def test_x3_condition_3_fails_on_a_mode_mismatch():
    c = _good()
    c["B2"]["mode"] = ("brief", "summary")
    assert _failed(c) == ["3. mode right in every case"]


def test_x3_condition_4_fails_when_a_line_has_no_decision():
    c = _good()
    c["R3"]["lines"] = {"lines": 5, "decided": 4}
    assert _failed(c) == ["4. no rubric line left without a decision"]


def test_x3_condition_5_fails_with_two_extras_in_a_case_including_r8():
    c = _good()
    c["R2"]["extras"] = ["x", "y"]
    assert _failed(c) == ["5. at most 1 extra criterion in each case"]
    c = _good()
    c["R8"]["extras"] = ["x", "y"]
    assert _failed(c) == ["5. at most 1 extra criterion in each case"]


@pytest.fixture
def x3_tag():
    s8_eval.set_tag("x3")
    yield
    s8_eval.set_tag("")


def _decide_nothing(system, user):
    return lines_reply(*[ans(int(n), False) for n in re.findall(r"^\[L(\d+)\]", user, re.M)])


def test_run_case_under_the_x3_tag_stops_after_extraction(x3_tag):
    case = next(c for c in s8_eval.load_cases() if c["id"] == "R8")
    empty = json.dumps({"criteria": []})
    p = gemini(_decide_nothing, empty, empty)  # one lines call (13 lines), two tables
    out = s8_eval.run_case(case, _labels(), p)
    assert "result" not in out and out["chosenMode"] == "rubric"
    assert out["extraction"]["promptVersion"] == "criteria-v3"
    ld = out["extraction"]["lineDecisions"]
    assert ld["lines"] == ld["decided"] > 0
    assert out["calls"] == len(p.calls) == 3 and p.replies == []


def test_the_tag_is_restored_after_the_x3_tests():
    assert s8_eval.TAG == ""


def test_a_word_rubric_with_only_tables_is_read_with_the_levels_prompt():
    # Codex's review (Entry 175): a table-only Word rubric must not fall back to the v1 prompt.
    import io as _io

    from docx import Document

    d = Document()
    t = d.add_table(rows=2, cols=3)
    for i, row in enumerate([("Criteria", "Excellent", "Poor"), ("Testing", "Unit tests for every query", "No tests")]):
        for j, text in enumerate(row):
            t.cell(i, j).text = text
    buf = _io.BytesIO()
    d.save(buf)
    sections = criteria.rubric_sections([], buf.getvalue(), criteria.DOCX)
    assert sections and all(sec.get("rubric") for sec in sections) and not any("lines" in sec for sec in sections)
    provider = ScriptedProvider(json.dumps({"criteria": [{"source_text": "Unit tests for every query", "marks": None}]}),
                                name="gemini")
    out = criteria.extract(sections, provider)
    assert out["promptVersion"] == criteria.RUBRIC_PROMPT_VERSION
    assert "highest level's cell" in provider.calls[0][0]
