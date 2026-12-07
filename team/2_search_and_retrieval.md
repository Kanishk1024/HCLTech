# Person 2: Search and Retrieval

Read `team/00_shared_contract.md` first. It has the data shapes, access rules and function names this document refers to.

## Your job in one sentence

Given a question and a logged-in user, return the handful of passages most likely to answer it, taken only from documents that user is allowed to read, each with a relevance score the next stage can trust.

This covers FR-02 (indexing and retrieval), the search side of FR-07 (access controls) and the "retrieval relevance" row of the judging table: relevant clauses rank highly and similar-sounding but irrelevant text is filtered out.

## What you own

```
policyqa/retrieval/
  embeddings.py   Gemini embeddings, local backup, on-disk cache
  index.py        Chroma collection and keyword index
  search.py       filter, vector search, keyword search, merge, rerank
  api.py          the functions other people call
tests/test_retrieval.py
```

## Functions you deliver

In `policyqa/retrieval/api.py`, with the exact signatures in the shared contract:

```python
def index_chunks(chunks: list[Chunk]) -> int
def delete_document(doc_id: str) -> None
def search(query: str, user: User, k: int = 6, include_superseded: bool = False,
           doc_ids: list[str] | None = None) -> list[Passage]
```

## How search works

```
question + user
  -> allowed = searchable_doc_ids(user, include_superseded)     (Person 1's function)
     if doc_ids was passed, allowed = allowed ∩ doc_ids
     if allowed is empty, return []
  -> vector search in Chroma, filtered to allowed, top 20
  -> keyword search (BM25) over chunks of allowed documents only, top 20
  -> merge the two lists with reciprocal rank fusion, keep top 12
  -> rerank those 12 with the cross-encoder, convert to a 0-1 score
  -> return the top k as Passage objects, each with a fresh DocumentRecord
```

The access filter is the first step and it is applied inside both searches. Restricted text must never be fetched and then thrown away afterwards, because that is how leaks happen. `doc_ids` can only narrow the allowed set, never widen it.

## Tasks, in order

### 1. Embeddings (`embeddings.py`)

- Default: LangChain's `GoogleGenerativeAIEmbeddings` with the model named in `config.EMBED_MODEL` (`gemini-embedding-001`).
- Documents must be embedded in document mode and questions in query mode (`RETRIEVAL_DOCUMENT` and `RETRIEVAL_QUERY` task types). Check that `embed_documents` and `embed_query` do this in the installed version, and set the task type explicitly if they do not.
- Embed this text for each chunk: `f"{title} | {section}\n{chunk.text}"`. The title and section help matching. Store the raw `chunk.text` as the Chroma document, not this prefixed text.
- **Cache:** the free tier has low rate limits. Keep a small SQLite or JSON cache keyed by the SHA-256 of the text plus the model name, so re-running the seed script does not re-embed. Send documents in batches and wait and retry on a rate-limit error.
- **Local backup:** `BAAI/bge-small-en-v1.5` through `sentence-transformers` on CPU. Vectors from different models cannot be mixed, so the backup uses its own Chroma collection. Index into both collections at indexing time. At search time use the Gemini collection, and fall back to the local one if the Gemini call fails or `config.USE_LOCAL_MODELS` is set.

### 2. Index (`index.py`)

- Chroma through `langchain-chroma`, stored in `storage/chroma/`. Collections: `policies_gemini` and `policies_local`.
- Use `chunk_id` as the Chroma ID so indexing the same chunk twice overwrites it.
- Metadata per chunk: `doc_id`, `section`, `page`. Chroma metadata must be plain strings and numbers, with no `None`.
- Do not store status, department or visibility in Chroma. They change when a version is approved, and the registry is the one place they live. You filter by `doc_id` only.
- `delete_document(doc_id)` removes that document's chunks from both collections.

### 3. Keyword search

- Use `rank_bm25` directly.
- BM25 has no metadata filter, so build it from the chunks of the allowed documents only. Get them with Person 1's `get_chunks(doc_id)`. With a few hundred chunks, building it per query is fast enough. You may cache one BM25 object per distinct set of allowed IDs.
- Tokenise simply: lowercase, split on non-alphanumeric characters, and keep tokens like `acme-fin-001` and `$500` whole, because users search for policy IDs and amounts. This is the reason we have keyword search at all: vector search is weak on exact IDs and numbers.

### 4. Merge and rerank (`search.py`)

- **Vector search:** Chroma query with the filter `{"doc_id": {"$in": allowed}}`.
- **Reciprocal rank fusion:** for each chunk, `score = sum(1 / (60 + rank))` over the lists it appears in. Write it yourself. It is ten lines. We do not use LangChain's `EnsembleRetriever`, because it cannot apply a per-user filter to the keyword side.
- **Rerank:** `cross-encoder/ms-marco-MiniLM-L-6-v2` through `sentence_transformers.CrossEncoder` on CPU, scoring `(query, chunk.text)` pairs. If the output is a raw logit, pass it through a sigmoid so the score is between 0 and 1.
- This score matters to Person 3. They abstain when the best score is below a threshold, so a question with no answer in the documents must get low scores. Check this on a few examples and tell Person 3 what range you see for good and bad matches.
- Build each `Passage` with the chunk, `get_document(doc_id)` read fresh from the registry, the score and the rank.

### 5. Measure it

Write a small script or test that runs 10 questions whose answer section you know, and prints whether the right chunk is in the top 5 and at what rank. Compare three settings: vector only, vector plus keyword, and vector plus keyword plus rerank. Give these numbers to Person 4 for the evaluation report. They are the evidence for the retrieval design.

## Working before the others are ready

- Until Person 1's functions exist, write a stub `get_chunks` and `searchable_doc_ids` that return 8 to 10 hand-made `Chunk` and `DocumentRecord` objects. Include two departments and one `department_only` document so you can test the filter.
- You need `schemas.py` and `config.py`. If Person 4 has not committed them, copy them from the shared contract.

## Tests (`tests/test_retrieval.py`)

- "When must expense reimbursement requests be submitted?" returns the expense policy's "General Principles" chunk in the top 3.
- Searching for `ACME-FIN-001` returns chunks of that policy first. This checks keyword search.
- An HR employee never gets a chunk from a Finance `department_only` document, whatever the query, including a query that quotes that document's text word for word. A Finance employee and the administrator do get it.
- With `include_superseded=False`, no passage comes from a superseded document. With `True`, they can appear.
- `doc_ids=[x]` returns passages only from document `x`, and passing a `doc_ids` the user may not read returns nothing.
- A nonsense question ("What is the airspeed of a swallow?") gets a top score below the range you see for real matches.
- Indexing the same chunks twice does not create duplicates.
- With `USE_LOCAL_MODELS=1`, search still returns sensible results from the local collection.

## Done when

- All the tests above pass against Person 1's real functions.
- `search` answers in a couple of seconds on the full 16-document set.
- Person 3 has your score ranges for good and bad matches.
- You have written a half-page note for the README: why hybrid search, how the access filter is applied, how the fallback index works, and your three-setting comparison numbers.
