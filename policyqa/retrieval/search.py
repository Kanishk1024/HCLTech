"""Hybrid search: vector + keyword, merged, then reranked.

    question + user
      -> allowed documents (registry decides, in code)
      -> vector search in Chroma, only inside the allowed documents   (top 20)
      -> keyword search (BM25), built only from the allowed chunks    (top 20)
      -> reciprocal rank fusion                                       (top 12)
      -> cross-encoder rerank, score 0 to 1                           (top k)

Restricted text is never fetched: both searches only ever see chunks of
documents the user may read.
"""
import math
import re

from rank_bm25 import BM25Okapi

from policyqa.retrieval import index
from policyqa.retrieval.embeddings import embed_query
from policyqa.schemas import Chunk, Passage, User

# The registry is looked up when a search runs, not when this module loads.
# Person 1's ingest code imports retrieval.api, so a top-level import here
# would be circular. Tests set `registry` to the stub directly.
registry = None


def _registry():
    if registry is not None:
        return registry
    try:
        from policyqa.ingest import api as real  # Person 1's real registry
        return real
    except ImportError:
        from policyqa.retrieval import stub_registry  # until Person 1 merges
        return stub_registry

RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
VECTOR_TOP = 20
KEYWORD_TOP = 20
FUSED_TOP = 12
RRF_K = 60

_reranker = None  # loaded on first use


def tokenize(text: str) -> list[str]:
    """Lowercase words, keeping IDs and amounts whole: acme-fin-001, $2,500, 4.1."""
    return re.findall(r"[a-z0-9$]+(?:[-.,/][a-z0-9]+)*", text.lower())


def _passage_text(title: str, chunk: Chunk) -> str:
    # Same format index.py embeds.
    return index.embed_text(title, chunk.section, chunk.text)


def _vector_hits(query: str, allowed: list[str], chunks: dict[str, Chunk]) -> list[str]:
    vector, model = embed_query(query)
    hits = index.query(vector, model, allowed, n=VECTOR_TOP)
    # Drop anything the registry doesn't know (a stale index entry).
    return [cid for cid, _ in hits if cid in chunks]


def _keyword_hits(query: str, chunks: dict[str, Chunk], titles: dict[str, str]) -> list[str]:
    ids = list(chunks)
    corpus = [tokenize(_passage_text(titles[chunks[c].doc_id], chunks[c])) for c in ids]
    query_tokens = tokenize(query)
    if not query_tokens or not any(corpus):
        return []
    scores = BM25Okapi(corpus).get_scores(query_tokens)
    ranked = sorted(zip(ids, scores), key=lambda pair: pair[1], reverse=True)
    return [cid for cid, score in ranked[:KEYWORD_TOP] if score > 0]


def _rrf(*ranked_lists: list[str]) -> list[tuple[str, float]]:
    """Reciprocal rank fusion: each list adds 1 / (60 + rank) for every chunk in it."""
    scores: dict[str, float] = {}
    for ranked in ranked_lists:
        for rank, cid in enumerate(ranked, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


def _rerank(query: str, candidates: list[str], chunks: dict[str, Chunk],
            titles: dict[str, str]) -> list[tuple[str, float]]:
    global _reranker
    if _reranker is None:
        from sentence_transformers import CrossEncoder
        _reranker = CrossEncoder(RERANK_MODEL, device="cpu")
    pairs = [(query, _passage_text(titles[chunks[c].doc_id], chunks[c])) for c in candidates]
    logits = _reranker.predict(pairs)
    # The model returns raw logits; the sigmoid turns them into 0 to 1 scores.
    scores = [1.0 / (1.0 + math.exp(-float(x))) for x in logits]
    return sorted(zip(candidates, scores), key=lambda pair: pair[1], reverse=True)


def retrieve(query: str, allowed_doc_ids: list[str], k: int = 6,
             use_keywords: bool = True, use_rerank: bool = True) -> list[Passage]:
    """Search inside the given documents only.

    use_keywords and use_rerank exist for the vector-only / hybrid / reranked
    comparison. With use_rerank=False the score is the fusion score scaled so
    the best is 1; it is not comparable with reranked scores.
    """
    allowed = list(dict.fromkeys(allowed_doc_ids))
    if not allowed or not query.strip():
        return []

    reg = _registry()
    docs = {d: reg.get_document(d) for d in allowed}
    titles = {d: doc.title for d, doc in docs.items()}
    chunks = {c.chunk_id: c for d in allowed for c in reg.get_chunks(d)}
    if not chunks:
        return []

    lists = [_vector_hits(query, allowed, chunks)]
    if use_keywords:
        lists.append(_keyword_hits(query, chunks, titles))
    fused = _rrf(*lists)[:FUSED_TOP]
    if not fused:
        return []

    if use_rerank:
        ranked = _rerank(query, [cid for cid, _ in fused], chunks, titles)
    else:
        best = fused[0][1]
        ranked = [(cid, score / best) for cid, score in fused]

    passages = []
    for cid, score in ranked:
        chunk = chunks[cid]
        if chunk.doc_id not in docs:  # safety net; should never happen
            continue
        passages.append(Passage(chunk=chunk, doc=docs[chunk.doc_id], score=score,
                                rank=len(passages) + 1))
        if len(passages) == k:
            break
    return passages


def search(query: str, user: User, k: int = 6, include_superseded: bool = False,
           doc_ids: list[str] | None = None) -> list[Passage]:
    """The contract function: best passages for this user, best first."""
    allowed = _registry().searchable_doc_ids(user, include_superseded)
    if doc_ids is not None:
        wanted = set(doc_ids)
        allowed = [d for d in allowed if d in wanted]  # can only narrow, never widen
    return retrieve(query, allowed, k=k)
