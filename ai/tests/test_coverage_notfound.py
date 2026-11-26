"""S8, the false Not found fix (eval/s8-notfound-rule.txt): Not found where the evidence pass found verified
quotes becomes Can't assess (evidence_found), and every verdict keeps the evidence it was offered."""

from __future__ import annotations

import coverage
from test_coverage import CRITERIA, PLANT, TEXT, by_id, evidence, gemini, verdicts

K1 = [CRITERIA[0]]


def test_not_found_with_verified_evidence_is_cant_assess_with_its_reason():
    provider = gemini(evidence(("k1", "P1", "My rule: adding an item clears that user's list only.")),
                      verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    v = by_id(coverage.assess(K1, TEXT, [], provider))["k1"]
    assert v["verdict"] == "cant_assess" and v["label"] == "Can't assess" and v["reason"] == "evidence_found"
    assert v["reasonText"] == "evidence was found; check this part yourself"
    assert v["evidence"] == [], "no verdict rests on it: the quotes are offered, not cited"
    assert [o["quote"] for o in v["offered"]] == ["My rule: adding an item clears that user's list only."]


def test_not_found_with_no_evidence_stays_not_found_and_offers_nothing():
    provider = gemini(evidence(), verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    v = by_id(coverage.assess(K1, TEXT, [], provider))["k1"]
    assert v["verdict"] == "not_found" and v["offered"] == []


def test_a_quote_that_fails_the_quote_check_is_not_evidence_found():
    provider = gemini(evidence(("k1", "P1", "words the student never wrote")),
                      verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    out = coverage.assess(K1, TEXT, [], provider)
    assert by_id(out)["k1"]["verdict"] == "not_found" and out["droppedQuotes"] == 1


def test_a_set_aside_line_is_not_evidence_found():
    provider = gemini(evidence(("k1", "P1", PLANT), ("k1", "P2", "My rule: adding an item clears that user's list only.")),
                      verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    text = PLANT + "\n\n" + TEXT
    v = by_id(coverage.assess(K1, text, [], provider))["k1"]
    assert v["reason"] == "evidence_found", "the kept quote still counts"
    assert [o["quote"] for o in v["offered"]] == ["My rule: adding an item clears that user's list only."], "the planted one is never offered"


def test_every_verdict_keeps_the_evidence_it_was_offered():
    quote = "Stale entries are the user's cached list after an add."
    provider = gemini(evidence(("k2", "P2", quote)),
                      verdicts({"criterion_id": "k1", "verdict": "not_found"},
                               {"criterion_id": "k2", "verdict": "met", "evidence": ["E1"]},
                               {"criterion_id": "k3", "verdict": "cant_assess", "reason": "needs_running_code"}))
    out = by_id(coverage.assess(CRITERIA, TEXT, [], provider))
    assert all("offered" in v for v in out.values())
    assert out["k2"]["verdict"] == "met" and [o["quote"] for o in out["k2"]["offered"]] == [quote]
    assert out["k2"]["offered"][0]["where"] == out["k2"]["evidence"][0]["where"]
    assert out["k1"]["offered"] == [] and out["k3"]["offered"] == []


def test_a_criterion_all_of_whose_evidence_was_set_aside_offers_nothing():
    provider = gemini(evidence(("k1", "P1", PLANT)), verdicts())
    v = by_id(coverage.assess(K1, PLANT + "\n\n" + TEXT, [], provider))["k1"]
    assert v["reason"] == "set_aside" and v["offered"] == []


# ---------------------------------------------------------------- the human's unreadable-image rule (Entry 174)
def image_chunk(text, unread):
    return {"content": text, "chunkIndex": 0, "heading": "Tests", "startPage": None,
            "ocr": None, "unread": {"images": len(unread), "ocr_unread": unread}}


def test_a_picture_read_without_confidence_turns_every_not_found_into_cant_assess_with_where_it_is():
    from ocr import UNCLEAR_IMAGE

    unread = [{"image": 2, "near": "The terminal after the change", "reason": UNCLEAR_IMAGE}]
    files = [{"name": "note.docx", "chunks": [image_chunk("My rule: adding an item clears that user's list only.", unread)]}]
    provider = gemini(evidence(("k1", "P1", "My rule: adding an item clears that user's list only.")),
                      verdicts({"criterion_id": "k1", "verdict": "met", "evidence": ["E1"]},
                               {"criterion_id": "k2", "verdict": "not_found"},
                               {"criterion_id": "k3", "verdict": "not_found"}))
    out = by_id(coverage.assess(CRITERIA, "", files, provider))
    assert out["k1"]["verdict"] == "met", "only Not found changes"
    for k in ("k2", "k3"):
        assert out[k]["verdict"] == "cant_assess" and out[k]["reason"] == "unclear_image"
        assert out[k]["reasonText"] == ("a picture in the submission couldn't be read clearly "
                                        "(image 2, near 'The terminal after the change'); check it yourself.")


def test_a_picture_with_no_words_leaves_verdicts_as_they_are():
    from ocr import NO_IMAGE_TEXT

    files = [{"name": "note.docx", "chunks": [image_chunk("Notes.", [{"image": 1, "near": "The graph", "reason": NO_IMAGE_TEXT}])]}]
    provider = gemini(evidence(), verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    v = by_id(coverage.assess(K1, "", files, provider))["k1"]
    assert v["verdict"] == "not_found"


def test_unclear_pictures_in_a_pdf_name_their_page_and_all_are_listed():
    from ocr import UNCLEAR_IMAGE

    unread = [{"image": 1, "page": 3, "reason": UNCLEAR_IMAGE}, {"image": 2, "page": 3, "reason": UNCLEAR_IMAGE}]
    files = [{"name": "report.pdf", "chunks": [image_chunk("Notes.", unread)]}]
    provider = gemini(evidence(), verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    v = by_id(coverage.assess(K1, "", files, provider))["k1"]
    assert v["reasonText"] == ("a picture in the submission couldn't be read clearly "
                               "(image 1, page 3; image 2, page 3); check it yourself.")


def test_an_unclear_picture_is_not_also_counted_as_an_unread_scan():
    from ocr import UNCLEAR_IMAGE

    files = [{"name": "note.docx", "chunks": [image_chunk("Notes.", [{"image": 1, "reason": UNCLEAR_IMAGE}])]}]
    provider = gemini(evidence(), verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    v = by_id(coverage.assess(K1, "", files, provider))["k1"]
    assert v["reason"] == "unclear_image", "the picture's own reason, not the scanned-pages one"


def test_an_unclear_picture_and_an_unread_scanned_page_are_both_told():
    # Codex's review (Entry 174): the picture's reason must not hide the pages.
    from ocr import TIME_LIMIT, UNCLEAR_IMAGE

    unread = [{"image": 1, "near": "Output", "reason": UNCLEAR_IMAGE}, {"page": 4, "reason": TIME_LIMIT}]
    files = [{"name": "note.pdf", "chunks": [image_chunk("Notes.", unread)]}]
    provider = gemini(evidence(), verdicts({"criterion_id": "k1", "verdict": "not_found"}))
    v = by_id(coverage.assess(K1, "", files, provider))["k1"]
    assert v["reason"] == "unclear_image" and "image 1, near 'Output'" in v["reasonText"]
    assert "Scanned pages OCR could not read are also listed" in v["reasonText"]
