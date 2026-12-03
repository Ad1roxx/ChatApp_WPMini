"""S8: a criterion that asks for something to look at, in a hand-in with pictures OCR found no text in, is Can't assess
whatever the text says (the human, 2026-12-03; BUILD_NOTES Entry 182). Every other criterion is judged as before."""

from __future__ import annotations

import pytest

import coverage
from ocr import NO_IMAGE_TEXT, TIME_LIMIT, UNCLEAR_IMAGE
from test_coverage import PLANT, by_id, evidence, gemini, verdicts

VISUAL = {"id": "k1", "text": "Neat and appropriate diagrams", "marks": 5}
OTHER = {"id": "k2", "text": "Explains the pipeline", "marks": None}
LINE = "Figure 1 shows the pipeline from ticket to queue."
GRAPH = {"image": 3, "near": "The results", "reason": NO_IMAGE_TEXT}


def chunk(text=LINE, unread=(), ocr=None, index=0):
    return {"content": text, "chunkIndex": index, "heading": "Design", "startPage": None, "ocr": ocr,
            "unread": {"images": 0, "ocr_unread": list(unread)}}


def read_image(n):
    return {"confidence": 95.0, "low": False, "source": "image", "image": n, "near": "The code"}


def word(*unread, read=()):
    return [{"name": "report.docx", "chunks": [chunk(unread=unread),
                                               *[chunk(f"code {n}", unread, read_image(n), index=n) for n in read]]}]


@pytest.mark.parametrize("text", [
    "Neat and appropriate diagrams", "Includes a labelled diagram", "Figures are numbered and captioned", "A graph of the results",
    "Uses charts to compare models", "Screenshots of the output", "Screen shots of each step", "Images of the prototype",
    "An architecture flowchart", "Image quality is good", "Coverage of content with neat and appropriate diagrams",
    "Includes a diagram of the Docker image build", "Shows a graph of the graph algorithm's running time",
    "Bar graph of sales figures",
])
def test_a_criterion_that_asks_for_something_to_look_at_is_visual(text):
    assert coverage.is_visual(text)


@pytest.mark.parametrize("text", [
    "Explains the pipeline", "Builds a Docker image", "Pushes the image to a registry", "Image pushed to Docker Hub",
    "Trains an image classifier", "Image processing steps are explained", "Uses a graph database", "Implements a graph algorithm",
    "Explains the dependency graph", "Sales figures are quoted with their source", "Works out or figures out the cause",
    "Deploys with a Helm chart", "Charter of the team", "Imagery in the poem", "Configures the server", "", None,
])
def test_the_same_words_used_for_something_else_are_not(text):
    assert not coverage.is_visual(text)


@pytest.mark.parametrize("said", ["not_found", "met", "partially_met"])
def test_with_a_picture_that_has_no_text_the_visual_criterion_is_cant_assess_and_the_other_is_unchanged(said):
    # Only k2 is asked about; the visual one's verdict, had the model given one, is not used.
    provider = gemini(evidence(("k1", "P1", LINE), ("k2", "P1", LINE)),
                      verdicts({"criterion_id": "k1", "verdict": said, "evidence": ["E1"]},
                               {"criterion_id": "k2", "verdict": "met", "evidence": ["E1"]}))
    out = coverage.assess([VISUAL, OTHER], "", word(GRAPH, read=(1, 2)), provider)
    v = by_id(out)
    assert (v["k1"]["verdict"], v["k1"]["label"], v["k1"]["reason"]) == ("cant_assess", "Can't assess", "pictures")
    assert v["k1"]["reasonText"] == "the submission has 3 pictures; check the diagrams yourself"
    assert v["k1"]["suggestedMarks"] is None and v["k1"]["evidence"] == []
    assert [o["quote"] for o in v["k1"]["offered"]] == [LINE], "what was found is still shown to the mentor"
    assert v["k2"]["verdict"] == "met"
    assert [x["criterionId"] for x in out["verdicts"]] == ["k1", "k2"], "the checklist's order"


def test_not_found_for_another_criterion_stays_not_found_beside_a_picture_with_no_text():
    provider = gemini(evidence(), verdicts({"criterion_id": "k2", "verdict": "not_found"}))
    v = by_id(coverage.assess([VISUAL, OTHER], "", word(GRAPH), provider))
    assert v["k1"]["reasonText"] == "the submission has 1 picture; check the diagrams yourself"
    assert v["k2"]["verdict"] == "not_found"


def test_a_visual_criterion_alone_asks_for_no_verdict():
    out = coverage.assess([VISUAL], "", word(GRAPH), gemini(evidence()))
    assert out["calls"] == 1, "the evidence pass only"


@pytest.mark.parametrize("files", [
    word(), word(read=(1, 2)), word({"page": 2, "reason": TIME_LIMIT}, read=(1,)),
], ids=["no pictures", "every picture was read", "an unread page is not a picture"])
def test_without_a_picture_that_has_no_text_a_visual_criterion_is_judged_as_before(files):
    provider = gemini(evidence(("k1", "P1", LINE)), verdicts({"criterion_id": "k1", "verdict": "met", "evidence": ["E1"]}))
    assert by_id(coverage.assess([VISUAL], "", files, provider))["k1"]["verdict"] == "met"


def test_pictures_are_counted_once_each_over_every_chunk_and_file():
    unread = [GRAPH, {"image": 4, "near": "x", "reason": UNCLEAR_IMAGE}, {"page": 9, "reason": TIME_LIMIT}]
    files = [{"name": "a.docx", "chunks": [chunk(unread=unread), chunk("b", unread, read_image(1), 1), chunk("c", unread, read_image(1), 2)]},
             {"name": "b.docx", "chunks": [chunk(unread=[GRAPH])]},
             {"name": "photo.png", "chunks": [chunk("", [{"page": 1, "reason": NO_IMAGE_TEXT}])]}]
    assert coverage.pictures_of(files) == (5, 3)


def test_a_planted_line_for_the_marker_is_still_set_aside_first():
    out = coverage.assess([VISUAL], PLANT, word(GRAPH), gemini(evidence(("k1", "P1", PLANT))))
    assert by_id(out)["k1"]["reason"] == "set_aside" and out["setAside"]


def test_the_real_word_file_counts_its_graph_and_its_two_screenshots():
    """The synthetic Word file of S7, read by the real OCR: two screenshots, a graph with no text, a small icon."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
    import s7_images
    from extract import extract_docx
    from ocr_queue import InlineOcr

    ocr = InlineOcr()
    entry = {"content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
    data, _ = s7_images.word_file()
    out = extract_docx(data, filename="n.docx", ocr=lambda document, pages: ocr.result(entry, document, pages))
    chunks = [{"content": s["text"], "chunkIndex": i, "ocr": s.get("ocr"), "unread": out["unread"]} for i, s in enumerate(out["sections"])]
    assert coverage.pictures_of([{"name": "n.docx", "chunks": chunks}]) == (3, 1)
