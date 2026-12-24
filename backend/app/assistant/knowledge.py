"""The knowledge base: indexes the support documents and searches them (RAG).

Search combines two rankings. Searching by meaning finds "how fast do you reply"
in a text about response targets. Searching by keyword finds exact terms such as
"reassign" or "P1", which the small embedding model often misses.
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from threading import Lock

import chromadb
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings as ChromaSettings
from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

from app.assistant.chunking import MAX_PASSAGE_CHARS, split_markdown
from app.utils.text import keywords

logger = logging.getLogger(__name__)

COLLECTION_NAME = "support_knowledge"

# The pack also holds instructions for developers and a list of test questions.
# Indexing the questions would make every one of them match itself, not an answer.
NOT_KNOWLEDGE = frozenset({"README.md", "10_rag_evaluation_questions.md"})

DOCUMENT_TYPES = {
    "01_ticket_lifecycle.md": "policy",
    "02_priority_and_sla.md": "policy",
    "03_roles_and_access.md": "policy",
    "04_comments_and_handover.md": "guide",
    "05_ticket_creation_and_triage.md": "guide",
    "06_troubleshooting.md": "guide",
    "07_faq.md": "faq",
    "08_assistant_boundaries.md": "policy",
    "09_fictional_products.md": "product",
}

# Every document is about support tickets, so these words do not tell which passage is
# right. With them, "What is the response target for tickets?" found passages that
# repeat the word "ticket", and not the one with the targets.
EVERYWHERE = re.compile(r"\b(?:support )?tickets?\b", re.IGNORECASE)

# A question is off topic when it does not mention tickets, shares no keyword with any
# passage, and even the most similar passage scores below this. Measured with
# scripts/evaluate_retrieval.py: when only the similarity decides, questions that the
# documents answer score 0.32 or more, and unrelated questions 0.22 or less.
MIN_SIMILARITY = 0.25

# Passages that the language model gets. In the same measurement, 5 left out the answer
# to five of 65 questions, and 7 to three.
RESULTS = 7

# Best matches taken from each ranking before the two are combined.
CANDIDATES = 30
# The usual constant for reciprocal rank fusion.
RANK_CONSTANT = 60

Vector = Sequence[float] | Sequence[int]
Embedder = Callable[[list[str]], list[Vector]]


class KnowledgeBaseError(Exception):
    """The knowledge base could not be read or searched."""


@dataclass(frozen=True)
class SearchResult:
    """A passage that may answer the question."""

    source: str
    heading: str
    text: str
    # Depends on the question, so it does not count when comparing passages.
    similarity: float = field(compare=False)


@lru_cache
def _minilm() -> ONNXMiniLM_L6_V2:
    return ONNXMiniLM_L6_V2(preferred_providers=["CPUExecutionProvider"])


def embed_with_minilm(texts: list[str]) -> list[Vector]:
    """Embed on this computer with all-MiniLM-L6-v2, so no text leaves it.

    The model (about 80 MB) is downloaded once, on first use.
    """
    return [vector.tolist() for vector in _minilm()(texts)]


class KnowledgeBase:
    """Search over the Markdown documents in one folder.

    The index is built on first use, and again at the next search after a document has
    changed, so there is no separate step that somebody can forget.
    """

    def __init__(
        self,
        documents_dir: Path,
        storage_dir: Path,
        *,
        embed: Embedder = embed_with_minilm,
        min_similarity: float = MIN_SIMILARITY,
    ) -> None:
        self._documents_dir = documents_dir
        self._storage_dir = storage_dir
        self.embed = embed
        self._min_similarity = min_similarity
        self._index: _Index | None = None
        self._lock = Lock()

    def search(self, question: str, limit: int = RESULTS) -> list[SearchResult]:
        """Return the best passages, or nothing if the question is off topic.

        An empty list lets the assistant say "the knowledge base does not cover
        this". A failure raises KnowledgeBaseError, because "I could not look" is a
        different answer from "I looked and found nothing".

        Passages on the right topic may still lack the answer. Only the language
        model can notice that, so its instructions tell it to check.
        """
        topic = EVERYWHERE.sub("", question)
        try:
            index = self._get_index()
            by_meaning = index.rank_by_meaning(self.embed([topic])[0])
            by_keyword = index.rank_by_keyword(topic)
        except KnowledgeBaseError:
            raise
        except Exception as exc:
            logger.exception("knowledge_search_failed")
            raise KnowledgeBaseError("The knowledge base search failed") from exc

        best_similarity = max(by_meaning.values(), default=0.0)
        mentions_tickets = topic != question
        if not (
            mentions_tickets or by_keyword or best_similarity >= self._min_similarity
        ):
            logger.info("knowledge_search passages=0 similarity=%.2f", best_similarity)
            return []

        # Reciprocal rank fusion: being near the top of either ranking counts, and
        # being near the top of both counts most.
        scores: dict[str, float] = {}
        for ranking in (list(by_meaning), by_keyword):
            for rank, passage_id in enumerate(ranking, start=1):
                points = 1 / (RANK_CONSTANT + rank)
                scores[passage_id] = scores.get(passage_id, 0.0) + points
        best = sorted(scores, key=lambda passage_id: -scores[passage_id])[:limit]
        results = [index.result(key, by_meaning.get(key, 0.0)) for key in best]
        logger.info(
            "knowledge_search passages=%s similarity=%.2f",
            len(results),
            best_similarity,
        )
        return results

    def passage_count(self) -> int:
        """Return how many passages are indexed, building the index if needed."""
        return self._get_index().size

    def _get_index(self) -> _Index:
        # Reading the few small files at every search takes less than a millisecond.
        documents = self._read_documents()
        fingerprint = _fingerprint(documents)
        with self._lock:
            if self._index is None or self._index.fingerprint != fingerprint:
                collection = self._open_or_build_collection(documents, fingerprint)
                self._index = _Index(collection, fingerprint)
            return self._index

    def _open_or_build_collection(
        self, documents: dict[str, str], fingerprint: str
    ) -> Collection:
        client = chromadb.PersistentClient(
            path=str(self._storage_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        exists = COLLECTION_NAME in [item.name for item in client.list_collections()]
        if exists:
            stored = client.get_collection(COLLECTION_NAME, embedding_function=None)
            up_to_date = (stored.metadata or {}).get("fingerprint") == fingerprint
            # One without content is left from an attempt that was interrupted.
            if up_to_date and stored.count():
                return stored

        ids: list[str] = []
        texts: list[str] = []
        metadatas: list[dict[str, str | bool]] = []
        for name, content in documents.items():
            version = hashlib.sha256(content.encode()).hexdigest()[:8]
            for number, passage in enumerate(split_markdown(content), start=1):
                ids.append(f"{name}#{number}")
                # The heading is searched too, because it often names the topic.
                texts.append(f"{passage.heading}\n{passage.text}")
                metadatas.append(
                    {
                        "source": name,
                        "heading": passage.heading,
                        "document_type": DOCUMENT_TYPES.get(name, "other"),
                        "version": version,
                        "synthetic": True,
                    }
                )
        # This can fail, for example without internet at the first start. So it comes
        # before anything is stored that looks like a complete index.
        embeddings = self.embed(texts)
        if exists:
            client.delete_collection(COLLECTION_NAME)
        collection = client.create_collection(
            COLLECTION_NAME,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
            metadata={"fingerprint": fingerprint},
        )
        collection.add(
            ids=ids,
            documents=texts,
            metadatas=list(metadatas),
            embeddings=embeddings,
        )
        logger.info(
            "knowledge_indexed documents=%s passages=%s", len(documents), len(ids)
        )
        return collection

    def _read_documents(self) -> dict[str, str]:
        documents = {
            path.name: path.read_text(encoding="utf-8")
            for path in sorted(self._documents_dir.glob("*.md"))
            if path.name not in NOT_KNOWLEDGE
        }
        if not documents:
            raise KnowledgeBaseError(f"No documents found in {self._documents_dir}")
        return documents


class _Index:
    """The same passages, searchable by meaning (Chroma) and by keyword (SQLite)."""

    def __init__(self, collection: Collection, fingerprint: str) -> None:
        self._collection = collection
        self.fingerprint = fingerprint
        stored = collection.get(include=["documents", "metadatas"])
        self._passages = {
            passage_id: (metadata, text)
            for passage_id, metadata, text in zip(
                stored["ids"],
                stored["metadatas"] or [],
                stored["documents"] or [],
                strict=True,
            )
        }
        self._lock = Lock()
        self._keywords = sqlite3.connect(":memory:", check_same_thread=False)
        self._keywords.execute(
            "CREATE VIRTUAL TABLE passages USING fts5("
            "id UNINDEXED, text, tokenize='porter unicode61')"
        )
        self._keywords.executemany(
            "INSERT INTO passages (id, text) VALUES (?, ?)",
            [(key, text) for key, (_metadata, text) in self._passages.items()],
        )

    @property
    def size(self) -> int:
        return len(self._passages)

    def rank_by_meaning(self, vector: Vector) -> dict[str, float]:
        """Return passage ids with their similarity, most similar first."""
        found = self._collection.query(
            query_embeddings=[vector],
            n_results=min(CANDIDATES, self.size),
            include=["distances"],
        )
        distances = (found["distances"] or [[]])[0]
        return {
            passage_id: 1 - distance
            for passage_id, distance in zip(found["ids"][0], distances, strict=True)
        }

    def rank_by_keyword(self, question: str) -> list[str]:
        """Return ids of passages that share a word with the question, best first."""
        words = keywords(question)
        if not words:
            return []
        # Each word is quoted, so nothing in it is read as search syntax.
        expression = " OR ".join(f'"{word}"' for word in words)
        with self._lock:
            rows = self._keywords.execute(
                "SELECT id FROM passages WHERE passages MATCH ? "
                "ORDER BY bm25(passages) LIMIT ?",
                (expression, CANDIDATES),
            ).fetchall()
        return [str(row[0]) for row in rows]

    def result(self, passage_id: str, similarity: float) -> SearchResult:
        metadata, text = self._passages[passage_id]
        return SearchResult(
            source=str(metadata["source"]),
            heading=str(metadata["heading"]),
            text=text,
            similarity=round(similarity, 3),
        )


def _fingerprint(documents: dict[str, str]) -> str:
    """Identify the documents and the settings that an index was built from."""
    digest = hashlib.sha256(str(MAX_PASSAGE_CHARS).encode())
    for name, content in documents.items():
        digest.update(f"{name}\0{content}\0".encode())
    return digest.hexdigest()
