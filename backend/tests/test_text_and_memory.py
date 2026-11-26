import math

from app.core.text import (
    overlap_score,
    split_sentences,
    stem,
    support_score,
    terms,
    tokenize,
    truncate,
)
from app.memory.store import HashingEmbedder, InMemoryStore, chunk_text, cosine


def test_tokenize_removes_stopwords_and_stems():
    assert tokenize("The batteries are charging") == ["batteries", "charging"]
    assert stem("batteries") == "batter"
    assert terms("charging batteries") == {"charg", "batter"}


def test_split_sentences_respects_line_breaks():
    text = "Title Without Period\nFirst sentence is long enough here. Second sentence is also long."
    assert split_sentences(text) == [
        "First sentence is long enough here.",
        "Second sentence is also long.",
    ]


def test_overlap_and_support_scores():
    assert overlap_score("solid-state batteries", "Solid-state batteries are safer") == 1.0
    assert overlap_score("", "anything") == 0.0
    assert 0 < support_score("batteries charge quickly", "batteries are big") < 1


def test_truncate():
    assert truncate("abc", 5) == "abc"
    assert truncate("abcdefgh", 5).endswith("…")


def test_hashing_embedder_is_normalised_and_deterministic():
    emb = HashingEmbedder(dim=64)
    a, b = emb.embed("solid state battery"), emb.embed("solid state battery")
    assert a == b
    assert math.isclose(math.sqrt(sum(v * v for v in a)), 1.0, rel_tol=1e-6)
    assert cosine(a, emb.embed("solid state battery cells")) > cosine(a, emb.embed("remote work"))


def test_chunk_text_groups_sentences():
    content = " ".join(f"Sentence number {i} is about batteries." for i in range(40))
    chunks = chunk_text(content, max_chars=200)
    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)


async def test_in_memory_store_query_ranks_relevant_chunks():
    store = InMemoryStore()
    await store.add("run1", 1, "Solid-state batteries use a solid electrolyte instead of liquid.")
    await store.add("run1", 2, "Remote work saves commuting time for employees every day.")
    await store.add("run2", 3, "Unrelated run data about batteries and electrolytes.")
    results = await store.query("run1", "solid electrolyte batteries", k=2)
    assert results[0].source_id == 1
    assert all(r.source_id in (1, 2) for r in results)
    assert "solid electrolyte" in await store.source_text("run1", 1)
    assert await store.source_text("run1", 99) == ""
