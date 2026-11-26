"""Per-session vector memory: researched page chunks retrievable by later agents.

Embeddings default to a deterministic feature-hashing embedder (offline, no model download).
Storage is pgvector on PostgreSQL, or an in-process store for SQLite/tests.
"""

from __future__ import annotations

import hashlib
import itertools
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.text import split_sentences, stem, tokenize

DIM = 256


@dataclass(slots=True)
class MemoryChunk:
    source_id: int
    text: str
    score: float = 0.0


class HashingEmbedder:
    """Signed feature hashing of unigrams + bigrams, L2-normalised."""

    def __init__(self, dim: int = DIM) -> None:
        self.dim = dim

    def embed(self, value: str) -> list[float]:
        vec = [0.0] * self.dim
        toks = [stem(t) for t in tokenize(value)]
        feats = toks + [f"{a}_{b}" for a, b in itertools.pairwise(toks)]
        for feat in feats:
            digest = hashlib.blake2b(feat.encode(), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if digest[4] & 1 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


def chunk_text(content: str, max_chars: int = 600) -> list[str]:
    chunks: list[str] = []
    current = ""
    for sentence in split_sentences(content):
        if current and len(current) + len(sentence) + 1 > max_chars:
            chunks.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        chunks.append(current)
    return chunks


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


class MemoryStore(ABC):
    def __init__(self, embedder: HashingEmbedder | None = None) -> None:
        self.embedder = embedder or HashingEmbedder()

    @abstractmethod
    async def add(self, run_id: str, source_id: int, content: str) -> int: ...

    @abstractmethod
    async def query(self, run_id: str, query: str, k: int = 4) -> list[MemoryChunk]: ...

    @abstractmethod
    async def source_text(self, run_id: str, source_id: int) -> str: ...

    async def setup(self) -> None:  # pragma: no cover - default no-op
        return None


class InMemoryStore(MemoryStore):
    def __init__(self, embedder: HashingEmbedder | None = None) -> None:
        super().__init__(embedder)
        self._data: dict[str, list[tuple[int, str, list[float]]]] = {}

    async def add(self, run_id: str, source_id: int, content: str) -> int:
        chunks = chunk_text(content)
        bucket = self._data.setdefault(run_id, [])
        bucket.extend((source_id, c, self.embedder.embed(c)) for c in chunks)
        return len(chunks)

    async def query(self, run_id: str, query: str, k: int = 4) -> list[MemoryChunk]:
        q = self.embedder.embed(query)
        scored = [
            MemoryChunk(sid, chunk, round(cosine(q, emb), 4))
            for sid, chunk, emb in self._data.get(run_id, [])
        ]
        return sorted(scored, key=lambda c: c.score, reverse=True)[:k]

    async def source_text(self, run_id: str, source_id: int) -> str:
        return " ".join(c for sid, c, _ in self._data.get(run_id, []) if sid == source_id)


class PgVectorStore(MemoryStore):
    def __init__(self, engine: AsyncEngine, embedder: HashingEmbedder | None = None) -> None:
        super().__init__(embedder)
        self.engine = engine

    async def setup(self) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.execute(
                text(
                    f"""CREATE TABLE IF NOT EXISTS memory_chunks (
                        id BIGSERIAL PRIMARY KEY,
                        run_id VARCHAR(32) NOT NULL,
                        source_id INTEGER NOT NULL,
                        content TEXT NOT NULL,
                        embedding vector({self.embedder.dim}) NOT NULL)"""
                )
            )
            await conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_memory_run ON memory_chunks (run_id)")
            )

    @staticmethod
    def _vec(values: list[float]) -> str:
        return "[" + ",".join(f"{v:.6f}" for v in values) + "]"

    async def add(self, run_id: str, source_id: int, content: str) -> int:
        chunks = chunk_text(content)
        if not chunks:
            return 0
        async with self.engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO memory_chunks (run_id, source_id, content, embedding) "
                    "VALUES (:run_id, :source_id, :content, CAST(:embedding AS vector))"
                ),
                [
                    {
                        "run_id": run_id,
                        "source_id": source_id,
                        "content": c,
                        "embedding": self._vec(self.embedder.embed(c)),
                    }
                    for c in chunks
                ],
            )
        return len(chunks)

    async def query(self, run_id: str, query: str, k: int = 4) -> list[MemoryChunk]:
        async with self.engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT source_id, content, 1 - (embedding <=> CAST(:q AS vector)) AS score "
                    "FROM memory_chunks WHERE run_id = :run_id "
                    "ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
                ),
                {"q": self._vec(self.embedder.embed(query)), "run_id": run_id, "k": k},
            )
            return [MemoryChunk(r.source_id, r.content, round(float(r.score), 4)) for r in rows]

    async def source_text(self, run_id: str, source_id: int) -> str:
        async with self.engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT content FROM memory_chunks WHERE run_id = :run_id "
                    "AND source_id = :sid ORDER BY id"
                ),
                {"run_id": run_id, "sid": source_id},
            )
            return " ".join(r.content for r in rows)
