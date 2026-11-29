"""The chunk store: embeddings in, vector search out.

The one thing worth reading carefully is `search`. The mentorship filter and
the viewer filter are passed to `$vectorSearch` itself, not applied to its
results. Filtering afterwards would mean the index had already spent its
`numCandidates` budget on documents the caller may not see — so a query could
come back empty *because* the nearest neighbours belonged to someone else, and
the fix would look like "ask for more candidates" rather than "this is wrong".
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Iterable

from bson import ObjectId
from pymongo import MongoClient
from pymongo.operations import SearchIndexModel

import appdb
import chunking
import sources

from config import (
    CANDIDATE_K,
    CHUNKS_COLLECTION,
    DB_NAME,
    DIVERSITY,
    DIVERSITY_CAP,
    DIVERSITY_MARGIN,
    EMBEDDING_DIMS,
    EMBEDDING_MODEL,
    MONGODB_URI,
    QUERY_INSTRUCTION,
    RERANK,
    RERANK_BATCH_SIZE,
    RERANK_MODEL,
    SERVED_K,
    VECTOR_INDEX,
)

DIVERSITY_MODES = ("none", "soft_cap")

log = logging.getLogger(__name__)

_model = None
_reranker = None

# Since S1.5 two threads use the models at once: the request thread searching
# and the sync worker indexing. Without a lock both can find `_model` empty and
# each load a copy - seconds of CPU apiece, while a search waits behind them.
_load_lock = threading.Lock()


def embedder():
    """Loaded once: importing torch costs seconds, not milliseconds.

    The service loads it at start-up (app.py) rather than on the first search.
    check_freshness.py found why: lazily, the first search after a start
    queued behind the model loading and the worker's first embedding pass, and
    ran past Express's 15-second timeout - a 502 for the first person to ask.
    """
    global _model
    with _load_lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model


def reranker():
    """The cross-encoder, loaded once. Same reasoning as `embedder`."""
    global _reranker
    with _load_lock:
        if _reranker is None:
            from sentence_transformers import CrossEncoder

            _reranker = CrossEncoder(RERANK_MODEL)
    return _reranker


def _normalise(scores: list[float]) -> list[float]:
    """Squash scores to 0-1 across THIS query's candidates.

    Cross-encoder outputs are raw logits on an arbitrary scale - roughly -11 to
    +11 here - so a margin expressed as a number only means something once they
    are on a fixed scale. Min-max over the candidate set is the simplest mapping
    that gives one.

    The caveat is worth stating because it has bitten this project once already
    (Entry 41): a normalised 1.0 means "the best of these candidates", not
    "good". It is right for ordering inside one query and wrong for comparing
    across queries, which is exactly why no threshold is built on it.
    """
    if not scores:
        return []
    low, high = min(scores), max(scores)
    if high - low < 1e-9:
        return [1.0] * len(scores)
    return [(s - low) / (high - low) for s in scores]


def _record_of(chunk: dict) -> tuple:
    """Which record a chunk belongs to, for the purpose of diversity.

    A file's chunks and the hand-in text they were attached to are one record,
    not two: the thing being limited is "one record taking every slot", and a
    PDF plus the note above it is still one hand-in. For a record's own text
    the parent fields are empty and this is just its own identity.
    """
    return (
        chunk.get("parentType") or chunk["sourceType"],
        chunk.get("parentId") or chunk["sourceId"],
    )


def soft_cap(chunks: list[dict], k: int, cap: int, margin: float) -> list[dict]:
    """Take chunks in rank order, yielding a capped record's slot only when the
    alternative is close behind.

    Ported from RAG-Project `rag/retrieve.py` at commit 695795a, with the key
    changed from the arXiv id to the mentorship record.

    A fixed cap is unconditional, and that is its flaw: there it left
    comparison questions at full recall while dropping single-source precision
    from 0.88 to 0.64, because when one document genuinely owns the answer,
    forcing two foreign chunks into the results buys no recall and costs two
    slots. Here a capped record's chunk is skipped only if some under-cap
    record has a candidate within `margin` of it. Diversity is what decides
    when relevance cannot, rather than a quota imposed on top of it.

    Nothing is ever dropped to satisfy the cap: deferred chunks come back at
    the end rather than returning fewer than `k`. A cap that silently shrinks
    the context is worse than one that bends.
    """
    if not chunks:
        return []

    relevance = _normalise([c["score"] for c in chunks])
    selected: list[dict] = []
    deferred: list[dict] = []
    per_record: dict[tuple, int] = {}

    for index, chunk in enumerate(chunks):
        if len(selected) >= k:
            break
        record = _record_of(chunk)

        if per_record.get(record, 0) < cap:
            selected.append(chunk)
            per_record[record] = per_record.get(record, 0) + 1
            continue

        best_alternative = max(
            (
                relevance[j]
                for j in range(index + 1, len(chunks))
                if per_record.get(_record_of(chunks[j]), 0) < cap
            ),
            default=None,
        )
        if best_alternative is not None and relevance[index] - best_alternative <= margin:
            deferred.append(chunk)
        else:
            selected.append(chunk)
            per_record[record] = per_record.get(record, 0) + 1

    for chunk in deferred:
        if len(selected) >= k:
            break
        selected.append(chunk)

    return selected


def _encode(texts: list[str]) -> list[list[float]]:
    # Normalising to unit length makes a dot product exactly a cosine, so every
    # score sits on a comparable scale and the index can rank by cosine
    # cheaply. The vector index is declared with "similarity": "cosine", which
    # normalises internally too; doing it here as well means the vectors stored
    # and the vectors compared are the same numbers, and a score computed by
    # hand matches the one Atlas returns.
    vectors = embedder().encode(texts, normalize_embeddings=True)
    return [v.tolist() for v in vectors]


def embed_passages(texts: list[str]) -> list[list[float]]:
    """Embed indexed text: bare, with no instruction prefix."""
    return _encode(texts)


def embed_query(query: str) -> list[float]:
    """Embed a search query, with the model's query instruction if it has one.

    BGE models are trained **asymmetrically**: passages are embedded bare and
    queries carry an instruction prefix. That is not decoration, it is how the
    model was fine-tuned — a question and the passage answering it are not
    paraphrases of each other. "What is the marking scheme?" shares little
    surface form with "Each criterion is worth ten marks."

    Getting it wrong fails quietly: everything still runs and results are still
    returned, they are just measurably worse. Prefixing the *passages* as well
    would be the same mistake twice, which is why the two directions are
    separate functions rather than one with a flag that defaults to something.
    """
    return _encode([f"{QUERY_INSTRUCTION}{query}"])[0]


class ModelMismatch(RuntimeError):
    """The index was embedded by a different model than this process uses."""


def read_time_check(records, hits: list[dict], viewer_id: str) -> tuple[list[dict], list[tuple]]:
    """Keep only the candidates whose source still says what the chunk says.

    This is what makes the index correct rather than merely usually fresh. A
    sync can be missed - the service was down, the request timed out - but
    this runs on every search, against the records as they are now, so a missed
    event can only ever delay an *addition*. It can never let a removal be
    seen. A chunk is dropped if:

    - it carries no version (written before S1.5: it cannot prove it is current)
    - its source record is gone
    - its file is no longer on that record
    - its source would no longer be indexed - an ended mentorship, a hand-in
      whose text was cleared - by the same rule the indexer applies
    - the caller is no longer among the source's viewers
    - its version is older than the record's current one

    Every rule is called from `sources.py`, the same functions the indexer
    uses. The check can only remove candidates, never add one: it iterates the
    hits it was given and returns a subset of them.

    The permission filter stays inside `$vectorSearch`. This is a second test
    of the same question against fresher data, not a replacement for the first.

    Returns `(kept, dropped)`; `dropped` is `(hit, reason)` pairs, each logged.
    """
    if not hits:
        return [], []

    loaded = sources.load_records(records, hits)
    kept: list[dict] = []
    dropped: list[tuple] = []

    for hit in hits:
        version = hit.get("sourceVersion")
        if version is None:
            dropped.append((hit, "no version - written before S1.5; a re-index fixes it"))
            continue

        entry, reason = sources.current_entry(loaded, hit)
        if entry is None:
            dropped.append((hit, reason))
        elif viewer_id not in entry["viewers"]:
            dropped.append((hit, "caller is no longer a viewer"))
        elif entry["version"] is None:
            dropped.append((hit, "the record has no version"))
        elif version < entry["version"]:
            dropped.append((hit, "stale - the record changed after this was indexed"))
        else:
            if hit["sourceType"] == "attachment":
                # The parent's title comes from the assignment and is not part
                # of a file's version, so it is filled from the live record
                # here and can never be stale.
                hit["parentTitle"] = entry["parent_title"]
            kept.append(hit)

    for hit, reason in dropped:
        log.info(
            "dropped %s %s (%s) in %s: %s",
            hit["sourceType"],
            hit["sourceId"],
            hit.get("title"),
            hit.get("mentorshipId"),
            reason,
        )
    return kept, dropped


class ChunkStore:
    def __init__(self, uri: str = MONGODB_URI, db_name: str = DB_NAME, records=None):
        self.client = MongoClient(uri)
        self.db = self.client[db_name]
        self.chunks = self.db[CHUNKS_COLLECTION]
        self._model_checked = False
        # The app's database, read-only, for the read-time check. Opened on the
        # first search unless one is given: the evaluation hands in its fixture.
        self._records = records
        # What the last search's check did - read by evaluate.py to measure the
        # check's cost and to show it drops nothing on a fresh index.
        self.last_check_ms = 0.0
        self.last_dropped: list[tuple] = []

    @property
    def records(self):
        if self._records is None:
            self._records = appdb.connect()
        return self._records

    def assert_model_matches(self) -> None:
        """Refuse to search vectors made by a different model.

        Two models of the same width produce vectors the index accepts without
        complaint and that mean nothing to each other: a bge-small query
        against MiniLM vectors returns plausible-looking chunks, ranked at
        random. `numDimensions` cannot catch it - both are 384 - and nothing
        downstream looks wrong. It happened during this sprint's own review:
        `evaluate.py` rebuilds the index with whatever model it was run with,
        and a run with a MiniLM override left the next bge-small search at
        0.16 recall@1 instead of 0.74, with no error anywhere.

        Ported in spirit from RAG-Project's `store.assert_matches(embedder)`,
        which S1 had not brought across. Checked once per process, on the
        first search, because the answer cannot change without a re-index.
        """
        models = [m for m in self.chunks.distinct("embeddingModel") if m]
        if models and models != [EMBEDDING_MODEL]:
            raise ModelMismatch(
                f"the index holds vectors from {models}, but this process embeds "
                f"queries with {EMBEDDING_MODEL!r}. Re-run ingest.py --drop."
            )
        self._model_checked = True

    # ---------------- index ----------------

    def ensure_vector_index(self, wait: bool = True) -> str:
        # A search index belongs to a collection, and the server refuses to
        # create one on a namespace that does not exist. On a first run nothing
        # has been inserted yet, so the collection is created deliberately
        # rather than as a side effect of the first write.
        if CHUNKS_COLLECTION not in self.db.list_collection_names():
            self.db.create_collection(CHUNKS_COLLECTION)

        # One copy of each chunk, enforced by the database. Syncs in this
        # process are serialised by a lock (sync.py); this covers what a lock
        # cannot - the ingest CLI running while the service is - by making a
        # second copy fail to insert rather than sit beside the first.
        self.chunks.create_index(
            [("mentorshipId", 1), ("sourceType", 1), ("sourceId", 1), ("chunkIndex", 1)],
            unique=True,
            name="one_copy_per_chunk",
        )

        existing = {i["name"] for i in self.chunks.list_search_indexes()}
        if VECTOR_INDEX in existing:
            return "already there"

        self.chunks.create_search_index(
            SearchIndexModel(
                name=VECTOR_INDEX,
                type="vectorSearch",
                definition={
                    "fields": [
                        {
                            "type": "vector",
                            "path": "embedding",
                            # 384 for both all-MiniLM-L6-v2 and
                            # bge-small-en-v1.5, which is why swapping between
                            # them needs no index rebuild — only a re-embed.
                            # A model with a different width would: the server
                            # rejects a query vector whose length does not
                            # match this number, so the mismatch is loud.
                            "numDimensions": EMBEDDING_DIMS,
                            "similarity": "cosine",
                        },
                        # Both are filter fields so they can be applied inside
                        # the search rather than after it.
                        {"type": "filter", "path": "mentorshipId"},
                        {"type": "filter", "path": "viewers"},
                    ]
                },
            )
        )

        if not wait:
            return "requested"

        for _ in range(60):
            for index in self.chunks.list_search_indexes():
                if index["name"] == VECTOR_INDEX and index.get("queryable"):
                    return "ready"
            time.sleep(2)
        raise TimeoutError("the vector index never became queryable")

    # ---------------- writing ----------------

    def replace_source(self, doc: dict, chunks: Iterable[dict]) -> int:
        """Re-index one source. Delete then insert, so editing a brief cannot
        leave the old wording retrievable beside the new.

        `chunks` are the dicts `chunking.chunk_document` returns: a `text` and,
        for an attachment, where in the file it came from.
        """
        pieces = [c for c in chunks if c.get("text", "").strip()]
        self.chunks.delete_many(
            {
                "mentorshipId": doc["mentorship_id"],
                "sourceType": doc["source_type"],
                "sourceId": doc["source_id"],
            }
        )
        if not pieces:
            if doc.get("marker"):
                self._insert_marker(doc)
            return 0

        headers = (
            chunking.context_headers(doc, pieces, self._party_names(doc["mentorship_id"]))
            if chunking.CONTEXT_HEADERS
            else [None] * len(pieces)
        )
        vectors = embed_passages(
            [chunking.text_for_models(c["text"], c.get("heading"), h) for c, h in zip(pieces, headers)]
        )
        self.chunks.insert_many(
            [
                {
                    "mentorshipId": doc["mentorship_id"],
                    "sourceType": doc["source_type"],
                    "sourceId": doc["source_id"],
                    "title": doc["title"],
                    "content": piece["text"],
                    # Read with the text by the embedder and the reranker, and nothing else.
                    "contextHeader": header,
                    "chunkIndex": i,
                    "viewers": doc["viewers"],
                    "visibility": doc["visibility"],
                    "ownerId": doc.get("owner_id"),
                    "url": doc.get("url"),
                    # Where a citation points, for an attachment: the record a
                    # person can open, which file, and which page or section of
                    # it. All None for a record's own text, which has no
                    # position worth naming.
                    "parentType": doc.get("parent_type"),
                    "parentId": doc.get("parent_id"),
                    "parentTitle": doc.get("parent_title"),
                    "attachmentId": doc.get("attachment_id"),
                    "fileKind": doc.get("file_kind"),
                    "assignmentId": doc.get("assignment_id"),
                    "heading": piece.get("heading"),
                    "sectionIndex": piece.get("section_index"),
                    "startPage": piece.get("start_page"),
                    "endPage": piece.get("end_page"),
                    # S7: {confidence, low} when the page was read by OCR, else None.
                    "ocr": piece.get("ocr"),
                    # What the file's extraction could not read (tables,
                    # images, pages with no text), the same on every chunk of
                    # the file. Stored, never searched or embedded.
                    "unread": doc.get("unread"),
                    # Which model made this vector, so a search by another one
                    # can be refused rather than quietly answered at random.
                    "embeddingModel": EMBEDDING_MODEL,
                    # Which version of the source this was built from. The
                    # read-time check drops a chunk older than its record, and
                    # one with no version at all: written before S1.5, it
                    # cannot prove it is current, so it fails closed.
                    "sourceVersion": doc.get("version"),
                    "embedding": vector,
                }
                for i, (piece, vector, header) in enumerate(zip(pieces, vectors, headers))
            ]
        )
        return len(pieces)

    def _insert_marker(self, doc: dict) -> None:
        """One chunk for a file OCR could read nothing usable from (Entry 178): no content and no embedding, so
        `$vectorSearch`, which indexes only documents with the vector field, never returns it; `file_chunks`, the
        gated read of one file, does, with what could not be read. Every gate field is set as on any chunk."""
        self.chunks.insert_one({
            "mentorshipId": doc["mentorship_id"],
            "sourceType": doc["source_type"],
            "sourceId": doc["source_id"],
            "title": doc["title"],
            "content": "",
            "chunkIndex": 0,
            "viewers": doc["viewers"],
            "visibility": doc["visibility"],
            "ownerId": doc.get("owner_id"),
            "url": doc.get("url"),
            "parentType": doc.get("parent_type"),
            "parentId": doc.get("parent_id"),
            "parentTitle": doc.get("parent_title"),
            "attachmentId": doc.get("attachment_id"),
            "fileKind": doc.get("file_kind"),
            "assignmentId": doc.get("assignment_id"),
            "heading": None,
            "sectionIndex": 0,
            "startPage": None,
            "endPage": None,
            "ocr": None,
            "unread": doc.get("unread"),
            "marker": True,
            "embeddingModel": EMBEDDING_MODEL,
            "sourceVersion": doc.get("version"),
        })

    def _party_names(self, mentorship_id: str) -> dict:
        """The two parties' display names, so that a header can turn them into roles."""
        mentorship = self.records.mentorships.find_one({"_id": ObjectId(mentorship_id)}, {"mentor": 1, "student": 1}) or {}

        def name(who: str) -> str:
            user = self.records.users.find_one({"_id": mentorship.get(who)}, {"displayName": 1}) if mentorship.get(who) else None
            return (user or {}).get("displayName", "")

        return {"mentor": name("mentor"), "student": name("student")}

    def reconcile(
        self, seen: set[tuple[str, str, str]], mentorship_ids: list[str] | None = None
    ) -> int:
        """Delete chunks whose source was not seen in this run.

        `replace_source` keeps one source honest, but it can only delete chunks
        it is handed a source for. Nothing deletes the chunks of a source that
        is simply **gone** — a removed attachment, a deleted hand-in, a
        mentorship that ended. Those chunks stay retrievable, and from S2 on a
        stale chunk is not merely wrong, it is wrong text quoted back to
        someone as though it were current.

        A full run passes `mentorship_ids=None` and reconciles the whole index,
        because a mentorship that no longer exists cannot appear in a list
        derived from the mentorships that do. A run scoped with `--mentorship`
        reconciles only within that mentorship: its own sources were all
        visited, nobody else's were, and deleting on the strength of a partial
        view would empty the index one mentorship at a time.

        A source is identified by **mentorship, type and id together**, not by
        type and id. One assignment can be set to several mentorships, and it
        is then one source in each of them with the same id in all - so keying
        on the pair alone makes any still-live copy vouch for every dead one,
        and a mentorship removed from a brief's list keeps its chunks forever.
        A test asserts this by ending one of two mentorships that share a brief.
        """
        scope: dict = (
            {} if mentorship_ids is None else {"mentorshipId": {"$in": list(mentorship_ids)}}
        )

        stale = [
            group["_id"]
            for group in self.chunks.aggregate(
                [
                    {"$match": scope},
                    {
                        "$group": {
                            "_id": {
                                "mentorshipId": "$mentorshipId",
                                "sourceType": "$sourceType",
                                "sourceId": "$sourceId",
                            }
                        }
                    },
                ]
            )
            if (
                group["_id"]["mentorshipId"],
                group["_id"]["sourceType"],
                group["_id"]["sourceId"],
            )
            not in seen
        ]
        if not stale:
            return 0

        return self.chunks.delete_many(
            {
                **scope,
                "$or": [
                    {
                        "mentorshipId": s["mentorshipId"],
                        "sourceType": s["sourceType"],
                        "sourceId": s["sourceId"],
                    }
                    for s in stale
                ],
            }
        ).deleted_count

    def drop_all(self) -> None:
        self.chunks.delete_many({})

    def wait_until_searchable(self, expected: int, timeout: float = 90.0) -> bool:
        """Block until the search index has caught up with the writes.

        Atlas indexes asynchronously: `insert_many` returns as soon as Mongo
        has the documents, while the search node sees them a moment later. A
        query issued in that window comes back empty — and an empty result is
        indistinguishable from "nothing matched", which is how the first
        version of the retrieval check managed to report that no other
        mentorship's chunks had leaked. Nothing had been returned at all.
        """
        if expected <= 0:
            return True

        probe = embed_query("indexing and caching")
        deadline = time.time() + timeout

        while time.time() < deadline:
            counted = list(
                self.chunks.aggregate(
                    [
                        {
                            "$vectorSearch": {
                                "index": VECTOR_INDEX,
                                "path": "embedding",
                                "queryVector": probe,
                                "numCandidates": max(expected * 5, 100),
                                "limit": expected,
                            }
                        },
                        {"$count": "n"},
                    ]
                )
            )
            if counted and counted[0]["n"] >= expected:
                return True
            time.sleep(1)

        return False

    # ---------------- reading ----------------

    def search(
        self,
        mentorship_id: str,
        viewer_id: str,
        query: str,
        k: int = SERVED_K,
        candidates: int | None = None,
        rerank: bool | None = None,
        diversity: str | None = None,
    ) -> list[dict]:
        """The served search: over-fetch, rerank, diversify, cut to k.

            vector search (30)  ->  cross-encoder  ->  soft cap  ->  k
                  recall             precision          coverage

        Each stage fixes a different failure. The bi-encoder encodes question
        and passage separately, which is what makes passages indexable and what
        limits it: a passage's vector was computed without knowing the question.
        The cross-encoder reads both together and cannot be precomputed, so it
        only ever sees the candidates. The cap exists because relevance ranking
        has no reason to spread results across records, and the nearest four
        chunks to a question are often four chunks of one document.

        `rerank` and `diversity` default to the configured behaviour and are
        parameters so that `evaluate.py` can measure each stage on its own -
        which is the only way the defaults were chosen.
        """
        rerank = RERANK if rerank is None else rerank
        diversity = DIVERSITY if diversity is None else diversity
        if diversity not in DIVERSITY_MODES:
            # Loud rather than lenient: an unknown value used to fall through
            # to "no diversity", so a typo in AI_DIVERSITY silently switched a
            # stage off while every number still looked plausible.
            raise ValueError(
                f"unknown diversity {diversity!r}; expected one of {DIVERSITY_MODES}"
            )

        if not self._model_checked:
            self.assert_model_matches()

        # Over-fetch only when something downstream will re-order the results.
        # Asking for 30 and keeping the first 4 of the same ordering would cost
        # the index 26 candidates' work and change nothing.
        wanted = max(k, CANDIDATE_K) if (rerank or diversity != "none") else k

        vector = embed_query(query)

        pipeline = [
            {
                "$vectorSearch": {
                    "index": VECTOR_INDEX,
                    "path": "embedding",
                    "queryVector": vector,
                    "numCandidates": candidates or max(wanted * 10, 50),
                    "limit": wanted,
                    "filter": {
                        "mentorshipId": {"$eq": mentorship_id},
                        "viewers": {"$in": [viewer_id]},
                    },
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "title": 1,
                    "content": 1,
                    "contextHeader": 1,
                    "sourceType": 1,
                    "sourceId": 1,
                    "chunkIndex": 1,
                    "url": 1,
                    "mentorshipId": 1,
                    "sourceVersion": 1,
                    "parentType": 1,
                    "parentId": 1,
                    "parentTitle": 1,
                    "attachmentId": 1,
                    "fileKind": 1,
                    "heading": 1,
                    "startPage": 1,
                    "endPage": 1,
                    "ocr": 1,
                    "score": {"$meta": "vectorSearchScore"},
                }
            },
        ]
        hits = list(self.chunks.aggregate(pipeline))

        # Before anything reorders them: the candidates' sources, as they are
        # now. If the app's database cannot be reached this raises, and the
        # search fails - closed, as the route's 502 - rather than returning
        # chunks nobody has checked.
        started = time.perf_counter()
        hits, self.last_dropped = read_time_check(self.records, hits, viewer_id)
        self.last_check_ms = (time.perf_counter() - started) * 1000

        # Reranking and capping only ever REORDER chunks the caller may already
        # see. The permission filter ran inside `$vectorSearch` above, so no
        # stage after this point can widen what came back - which is why these
        # are allowed to be the default at all.
        if rerank and hits:
            scores = reranker().predict(
                [(query, chunking.text_for_models(hit["content"], hit.get("heading"), hit.get("contextHeader"))) for hit in hits],
                batch_size=RERANK_BATCH_SIZE,
            )
            for hit, score in zip(hits, scores):
                hit["score"] = float(score)
            hits.sort(key=lambda hit: hit["score"], reverse=True)

        if diversity == "soft_cap":
            return soft_cap(hits, k, DIVERSITY_CAP, DIVERSITY_MARGIN)
        return hits[:k]

    def file_chunks(self, mentorship_id: str, viewer_id: str, file_id: str) -> list[dict]:
        """Every chunk of one attached file, in order, as this viewer may see it.

        For the Copilot's file summary (S4 Step 4). Not a search: nothing is
        ranked, and `search()` is untouched. The same two gates apply, though -
        the mentorship and viewer filter in the query, then the read-time check
        against the records as they are now - so a summary can never read a
        chunk a search for the same viewer could not return.
        """
        hits = list(
            self.chunks.find(
                {
                    "mentorshipId": mentorship_id,
                    "sourceType": "attachment",
                    "sourceId": file_id,
                    "viewers": viewer_id,
                },
                {"embedding": 0},
            ).sort("chunkIndex", 1)
        )
        kept, self.last_dropped = read_time_check(self.records, hits, viewer_id)
        return kept
