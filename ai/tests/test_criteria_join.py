"""Words broken by a narrow table cell joined in what the mentor sees (BUILD_NOTES Entry 176); the quote is kept as
the document spaces it. The vocabulary is the embedding model's own, on the machine; a fixed one is used where a
test is about the rule rather than the vocabulary."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import criteria
from providers import ScriptedProvider

EVAL = Path(__file__).resolve().parent.parent / "eval"
R8_PDF = EVAL / "s8-set" / "files" / "R8" / "rubric.pdf"
KNOWN = frozenset({"implementation", "and", "presentation", "case", "study", "in", "to", "on", "submission", "timely",
                   "abstract", "relevant", "points", "a", "s", "n", "e", "documentation",
                   "into", "one"})  # joined, these are words too: the test of keeping two words apart needs them


def test_a_word_a_narrow_cell_broke_is_joined():
    assert criteria.join_broken_words("Impleme ntation and Pres entation", KNOWN) == "Implementation and Presentation"


def test_three_pieces_are_joined_when_two_are_not_enough():
    assert criteria.join_broken_words("Timely s ubmissio n", KNOWN) == "Timely submission"


def test_words_that_are_words_on_their_own_stay_apart():
    assert criteria.join_broken_words("case study in to on e", KNOWN) == "case study in to on e"


def test_punctuation_around_a_broken_word_is_kept_and_a_chain_is_joined_in_both_places():
    assert criteria.join_broken_words("A bstract/relev ant points", KNOWN) == "Abstract/relevant points"


def test_spacing_elsewhere_is_kept_exactly():
    assert criteria.join_broken_words("|  | Documen tation |\n| x |", KNOWN) == "|  | Documentation |\n| x |"


def test_with_no_vocabulary_nothing_is_joined():
    assert criteria.join_broken_words("Impleme ntation", frozenset()) == "Impleme ntation"


def test_extraction_shows_the_joined_text_and_keeps_the_quote_as_the_document_spaces_it(monkeypatch):
    monkeypatch.setattr(criteria, "_VOCAB", KNOWN)
    table = "| Criteria | Excellent |\n| Impleme ntation and Pres entation | (10-8) Coverage |"
    reply = json.dumps({"criteria": [{"source_text": "Impleme ntation and Pres entation", "marks": None}]})
    out = criteria.extract([{"heading": "Table on page 1", "text": table}], ScriptedProvider(reply, name="gemini"))
    c = out["criteria"][0]
    assert c["sourceText"] == "Impleme ntation and Pres entation", "the quote is the document's own words"
    assert c["text"] == "Implementation and Presentation"
    assert criteria.quote_in_ignoring_spaces(c["sourceText"], table)


def test_on_r8_every_change_is_a_broken_word_joined():
    # The real vocabulary, on R8's committed rubric: exactly these joins, nothing else touched.
    changes = set()
    for sec in criteria.pdf_table_sections(R8_PDF.read_bytes()):
        for line in sec["text"].split("\n"):
            joined = criteria.join_broken_words(line)
            assert joined.replace(" ", "") == line.replace(" ", ""), "only spaces are removed"
            a, b = line.split(" "), joined.split(" ")
            import difflib
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
                if op != "equal":
                    changes.add((" ".join(a[i1:i2]), " ".join(b[j1:j2])))
    assert ("Impleme ntation", "Implementation") in changes and ("Pres entation", "Presentation") in changes
    assert ("Documen tation", "Documentation") in changes and ("s ubmissio n", "submission") in changes
    assert ("Excelle nt/partial", "Excellent/partial") in changes
    assert all(" " not in after for _, after in changes), "each change is one word made whole"
