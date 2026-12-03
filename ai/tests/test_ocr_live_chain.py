"""S7 in the running service (BUILD_NOTES Entry 181): a file goes from GridFS, through the OCR queue and the sync
worker, into the index, wired as app.py wires them.

Nothing is patched but the hook itself. The other OCR tests stand in for the file read, and so could not see that the
queue asked GridFS for a file by its id as a string, which finds nothing: no hand-in was ever read by OCR in the
running app until this test."""

from __future__ import annotations

import io

import pytest
from bson import ObjectId
from docx import Document

import appdb
import ocr
import sources
from ocr_queue import OcrQueue
from sync import SyncWorker
from test_attachments import DOCX_TYPE, PDF_TYPE, Corpus
from test_ocr import LINE, scan_pdf
from test_ocr_images import shot

pytestmark = pytest.mark.needs_mongo

SEEN = "Booked slot 14 for user 3"


def word_with_screenshot() -> bytes:
    d = Document()
    d.add_heading("Tests", 1)
    d.add_paragraph("The terminal after the change:")
    d.add_picture(io.BytesIO(shot([SEEN, "Slot 14 already taken"])))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


@pytest.mark.parametrize("make, name, kind, expected", [
    (word_with_screenshot, "note.docx", DOCX_TYPE, SEEN),
    (lambda: scan_pdf([[LINE]], dpi=150), "scan.pdf", PDF_TYPE, LINE),
    (lambda: shot([SEEN, "Slot 14 already taken"]), "shot.png", "image/png", SEEN),
], ids=["word file with a screenshot", "scanned pdf", "png"])
def test_a_hand_ins_picture_text_is_read_indexed_and_searchable(clean_search_store, test_app_db, monkeypatch, make, name, kind, expected):
    store, corpus = clean_search_store, Corpus(test_app_db)
    store._records = appdb.wrap(test_app_db)
    sid = corpus.submission(Corpus.M1, Corpus.ADITYA, files=[(make(), name, kind)])
    worker = SyncWorker(store, store.records)
    jobs = OcrQueue(store, store.records, lambda t, i: worker.submit(("source", t, i)))
    jobs.results.delete_many({})
    monkeypatch.setattr(sources, "OCR", jobs)
    worker.start()
    jobs.start()
    try:
        worker.submit(("source", "submission", str(sid)))
        worker.wait_until_idle()  # the first sync queues the file
        jobs.wait_until_idle()    # OCR reads it, stores it and queues a second sync
        worker.wait_until_idle()
        chunks = list(store.chunks.find({"sourceType": "attachment", "parentId": str(sid)}))
        assert expected in "\n".join(c.get("content") or "" for c in chunks)
        assert any(c.get("ocr") for c in chunks), "and says it was read by OCR"
        # Searchable, through the real search, by the two people it belongs to and nobody else.
        assert store.wait_until_searchable(store.chunks.count_documents({}))
        for viewer, sees in [(Corpus.ADITYA, True), (Corpus.PRIYA, True), (Corpus.ZARA, False)]:
            hits = store.search(Corpus.M1, viewer, expected, k=10, rerank=False, diversity="none")
            assert any(expected in h["content"] for h in hits) is sees, viewer
    finally:
        jobs.stop()
        worker.stop()
        jobs.results.delete_many({})


def test_the_bytes_are_found_by_the_id_in_either_form_and_a_malformed_one_finds_none(test_app_db):
    file_id = Corpus(test_app_db).put_file(b"bytes", "f.txt")
    records = appdb.wrap(test_app_db)
    assert sources._attachment_bytes(records, file_id) == b"bytes"
    assert sources._attachment_bytes(records, str(file_id)) == b"bytes"
    assert sources._attachment_bytes(records, ObjectId()) is None
    assert sources._attachment_bytes(records, "not an id") is None
