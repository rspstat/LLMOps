"""A small vector index in SQLite: passages with their vectors, searched by brute force.

A few thousand passages are scanned in milliseconds, so no vector database is used (decision
record in docs/architecture.md). Vectors are length-normalised float32, so the dot product is
the cosine similarity.
"""

import asyncio
import math
import operator
import sqlite3
from array import array
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from rag.chunking import Chunk
from rag.embedding import Embedder

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY, source TEXT NOT NULL, heading TEXT NOT NULL,
    text TEXT NOT NULL, vector BLOB NOT NULL
);
"""
_sumprod = getattr(math, "sumprod", None)


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return float(_sumprod(a, b)) if _sumprod else sum(map(operator.mul, a, b))


@dataclass(frozen=True, slots=True)
class Hit:
    chunk: Chunk
    score: float


def write_index(
    path: str | Path, chunks: Sequence[Chunk], vectors: Sequence[Sequence[float]], *, model: str
) -> None:
    """Write a new index file, replacing an old one."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    with sqlite3.connect(target) as db:
        db.executescript(_SCHEMA)
        db.execute("INSERT INTO meta VALUES ('model', ?)", (model,))
        db.execute("INSERT INTO meta VALUES ('dims', ?)", (str(len(vectors[0]) if vectors else 0),))
        db.executemany(
            "INSERT INTO chunks VALUES (?, ?, ?, ?, ?)",
            [
                (c.id, c.source, c.heading, c.text, array("f", v).tobytes())
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )
    # sqlite3's context manager commits but does not close
    db.close()


class Index:
    def __init__(self, path: str | Path) -> None:
        if not Path(path).is_file():
            raise FileNotFoundError(
                f"no search index at {path}: build it with `python -m rag.build`"
            )
        db = sqlite3.connect(path)
        try:
            meta = dict(db.execute("SELECT key, value FROM meta"))
            rows = db.execute("SELECT id, source, heading, text, vector FROM chunks").fetchall()
        finally:
            db.close()
        self.model = meta["model"]
        self.dims = int(meta["dims"])
        self._chunks = [Chunk(r[0], r[1], r[2], r[3]) for r in rows]
        self._vectors = [array("f", r[4]) for r in rows]

    def __len__(self) -> int:
        return len(self._chunks)

    @property
    def chunks(self) -> list[Chunk]:
        return list(self._chunks)

    def search(self, vector: Sequence[float], k: int) -> list[Hit]:
        scored = [(dot(vector, v), i) for i, v in enumerate(self._vectors)]
        scored.sort(reverse=True)
        return [Hit(self._chunks[i], score) for score, i in scored[:k]]


class Retriever(Protocol):
    name: str

    async def search(self, query: str, k: int) -> list[Hit]: ...


class IndexRetriever:
    def __init__(self, index: Index, embedder: Embedder) -> None:
        if embedder.name != index.model:
            raise ValueError(
                f"the index was built with {index.model!r}, not {embedder.name!r}: rebuild it"
            )
        self.name = f"index:{index.model}"
        self._index = index
        self._embedder = embedder

    async def search(self, query: str, k: int) -> list[Hit]:
        vector = (await asyncio.to_thread(self._embedder.embed, [query], "query"))[0]
        return self._index.search(vector, k)
