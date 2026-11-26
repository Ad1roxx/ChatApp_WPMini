"""S7: OCR off the sync path, with its own queue (BUILD_NOTES Entry 172).

Indexing runs on one background thread (sync.py). A 20-page scan read there would hold every
other sync behind it, so OCR never runs on that thread:

- When a sync extracts a PDF with pages that have no text layer or images worth reading, a Word
  file with pictures, or a PNG or JPEG (Entry 173), it asks `result()` for that file's stored OCR result. Found: the pages are indexed with it at once. Not found: the file is
  queued here, and the sync goes on without those pages, which are listed as waiting for OCR.
- This queue's own thread reads the file (ocr.ocr_pages, within the page and time limits),
  stores the result, and queues an ordinary sync of the record it hangs off. That sync finds
  the result, so there is one way into the index, not two.

A result is stored per GridFS file (a file is written once and never changes) and OCR version,
in the index's own database (`ocrResults`), beside the chunks made from it, and is no more
private than they are. When a file is no longer on its record, or the record is gone, its result
is deleted (`purge`), so the text of a deleted file does not outlive it here.
"""

from __future__ import annotations

import logging
import queue
import threading

import io

import pymupdf

import ocr
from extract import pages_without_text

log = logging.getLogger(__name__)

COLLECTION = "ocrResults"


class OcrQueue:
    def __init__(self, store, records, resync, *, reader=None):
        """`resync(parent_type, parent_id)` queues an ordinary sync of a record (SyncWorker.submit)."""
        self.results = store.db[COLLECTION]
        self.records = records
        self.resync = resync
        self.reader = reader  # for tests: stands in for ocr.ocr_pages
        self._queue: queue.Queue = queue.Queue()
        self._pending: set = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ---------------------------------------------------------------- called by a sync
    def result(self, entry: dict, document, pages: list[int]) -> dict | None:
        """The stored result for this file, or None after queueing it to be read."""
        file_id = str(entry["file_id"])
        stored = self.results.find_one({"fileId": file_id, "version": ocr.OCR_VERSION}, {"_id": 0, "result": 1})
        if stored:
            return stored["result"]
        self.submit(file_id, entry.get("parent_type"), entry.get("parent_id"), entry.get("content_type") or ocr.PDF)
        return None

    def submit(self, file_id: str, parent_type: str | None, parent_id: str | None,
               content_type: str = ocr.PDF) -> bool:
        with self._lock:
            if file_id in self._pending:
                return False
            self._pending.add(file_id)
        self._queue.put((file_id, parent_type, parent_id, content_type))
        return True

    def purge(self, parent_type: str, parent_id: str, current_file_ids: set[str]) -> int:
        """Delete stored results for files no longer on this record (all of them if it is gone)."""
        gone = self.results.delete_many({"parentType": parent_type, "parentId": str(parent_id),
                                         "fileId": {"$nin": sorted(current_file_ids)}})
        return gone.deleted_count

    # ---------------------------------------------------------------- the thread
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="ocr", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._queue.put(None)
        if self._thread:
            self._thread.join(timeout=30)

    def wait_until_idle(self) -> None:
        self._queue.join()

    def _loop(self) -> None:
        while True:
            job = self._queue.get()
            try:
                if job is None:
                    return
                self.run(*job)
            except Exception:  # noqa: BLE001 - one bad file must not stop the queue
                log.exception("OCR of file %s failed", job and job[0])
            finally:
                if job is not None:
                    with self._lock:
                        self._pending.discard(job[0])
                self._queue.task_done()

    def run(self, file_id: str, parent_type: str | None, parent_id: str | None,
            content_type: str = ocr.PDF) -> dict | None:
        """Read what one file needs read (ocr.read_any), store the result, and resync its record."""
        import sources

        data = sources._attachment_bytes(self.records, file_id)
        if data is None:
            return None
        result = read_file(content_type, data, self.reader)
        if parent_type and parent_id and file_id not in sources.attachment_file_ids(self.records, parent_type, parent_id):
            # The file left its record while it was being read: keep nothing of it.
            log.info("OCR of file %s not kept: it is no longer on %s %s", file_id, parent_type, parent_id)
            return None
        self.results.replace_one(
            {"fileId": file_id, "version": ocr.OCR_VERSION},
            {"fileId": file_id, "version": ocr.OCR_VERSION, "parentType": parent_type,
             "parentId": str(parent_id) if parent_id else None, "result": result},
            upsert=True,
        )
        log.info("OCR of file %s: %d page(s) and %d image(s) read, %d not read, %.1f s", file_id, len(result["pages"]), len(result.get("images") or []),
                 len(result["unread"]), result["seconds"])
        if parent_type and parent_id:
            self.resync(parent_type, str(parent_id))
        return result


def read_file(content_type: str, data: bytes, reader=None) -> dict:
    """Open a file of this type and read it. `reader(document, pages)` stands in for ocr.read_any in tests."""
    read = reader or (lambda document, pages: ocr.read_any(content_type, document, pages))
    if content_type == ocr.DOCX:
        from docx import Document

        return read(Document(io.BytesIO(data)), None)
    if content_type in ocr.READABLE_IMAGES:
        return read(data, None)
    document = pymupdf.open(stream=data, filetype="pdf")
    try:
        return read(document, pages_without_text(document))
    finally:
        document.close()


class InlineOcr:
    """For measurement runs and tools: read at once, on the calling thread, and keep nothing."""

    def __init__(self, reader=None):
        self.reader = reader

    def result(self, entry: dict, document, pages: list[int] | None) -> dict:
        ctype = entry.get("content_type") or ocr.PDF
        return (self.reader or (lambda d, p: ocr.read_any(ctype, d, p)))(document, pages)
