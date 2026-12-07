# Retrieval design

Retrieval finds the passages an answer is built from. Given a question and the logged-in user, it returns up to 6 passages, best first. Each has a relevance score from 0 to 1 and the current record of the document it came from.

## How a search runs

1. **Access first.** The registry lists the documents this user may read, excluding pending and superseded versions unless older versions are asked for. Both searches below run only inside that list. If the list is empty, nothing is searched.
2. **Vector search (top 20).** The question is embedded and compared with chunk embeddings in ChromaDB. Each chunk is embedded with its document title and section heading in front, which helps matching.
3. **Keyword search (top 20).** BM25 runs over the same permitted chunks. The tokeniser keeps policy IDs, amounts and section numbers whole (`acme-fin-001`, `$2,500`, `4.1`), which vector search handles poorly.
4. **Merge (top 12).** Reciprocal rank fusion combines the two lists: each list adds 1 / (60 + rank) for every chunk in it.
5. **Rerank (top 6).** A cross-encoder (`ms-marco-MiniLM-L-6-v2`, on CPU) reads the question and each passage together and scores the pair. Its output goes through a sigmoid to give the 0 to 1 score. The answering step uses this score to decide when to abstain.

## Why hybrid search with reranking

Vector search finds passages that mean the same thing in different words. Keyword search finds exact identifiers and numbers. Reranking reads each candidate against the question, which separates the clause that answers it from clauses that only share its vocabulary. The evaluation guidance asks for exactly this: "relevant source clauses rank highly and irrelevant similar wording is filtered."

On the test passages, answerable questions got top scores between 0.948 and 1.000, and unanswerable questions got 0.000. The comparison on the real documents is in `eval/retrieval_comparison.md`.

## Access control

Restricted text is never fetched, so it cannot leak through search. Neither search returns a chunk outside the user's permitted list:
- ChromaDB applies the document filter during the vector search itself.
- The keyword index is built per question from the permitted chunks only.

The vector index stores only each chunk's document ID, section, page and title. Status, department and visibility stay in the registry, because they change when a new version is approved. Search reads the registry fresh every time.

A test pastes a restricted document's text, word for word, as the question. A user without access gets nothing from that document. A user with access gets it first.

## Models and fallback

- **Embeddings:** `gemini-embedding-001` (3,072 numbers per vector), with documents and questions embedded in their separate retrieval modes.
- **Backup:** `BAAI/bge-small-en-v1.5`, run locally on CPU.

The two kinds of vector cannot be compared, so each chunk is stored in two collections: `policies_gemini` and `policies_local`. Search uses Gemini, and switches to the local collection when:
- Gemini is unreachable,
- there is no API key, or
- `USE_LOCAL_MODELS=1` is set.

Each query vector is labelled with the model that made it, and the index refuses to search a collection made by a different model. Chunks indexed while Gemini was down can be given Gemini vectors later with `backfill_gemini()`.

Every embedding is cached on disk in `storage/embed_cache.db`. Re-indexing or re-running the evaluation does not call the API again for text it has already seen, which keeps usage inside the free-tier limits.

## Limitations

- The keyword index is rebuilt for every question. This is fast for a few hundred chunks but would need caching for a large corpus.
- The abstain threshold was set on a small question set. It should be re-checked whenever documents are added.
- The reranker is trained on web search data, not policy text. It ranks well on our tests but has not been tuned for this domain.

## Files

| File | What it does |
|---|---|
| `api.py` | The only entry points other code uses: `index_chunks`, `delete_document`, `search` |
| `embeddings.py` | Gemini embeddings, local backup, on-disk cache |
| `index.py` | ChromaDB collections, access-filtered vector query, backfill |
| `search.py` | Keyword search, fusion, reranking |
| `compare.py` | Compares vector-only, hybrid and reranked search for the evaluation report |
| `stub_registry.py` | Temporary stand-in for the ingest registry; delete after merge |
