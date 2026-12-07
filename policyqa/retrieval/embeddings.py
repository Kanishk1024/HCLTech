"""Turn text into vectors for search.

Gemini (config.EMBED_MODEL) is used first. The local model LOCAL_MODEL is the
backup: it is used when there is no API key, when USE_LOCAL_MODELS=1, or when
a Gemini call fails. Vectors from the two models cannot be compared, so every
result says which model made it, and the index keeps them in separate
collections.

Every vector is cached on disk, so the same text is never embedded twice.
"""
import hashlib
import sqlite3
import time

import numpy as np

from policyqa import config

LOCAL_MODEL = "BAAI/bge-small-en-v1.5"
# bge models match questions to passages better with this prefix on the question.
LOCAL_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
GEMINI_BATCH_SIZE = 50
RETRY_WAITS = [5, 20]  # seconds to wait after a rate-limit error, then give up

_gemini = None  # created on first use
_local = None   # loaded on first use


# ---------- cache ----------

def _cache_path():
    config.STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    return config.STORAGE_DIR / "embed_cache.db"


def _key(model: str, task: str, text: str) -> str:
    return hashlib.sha256(f"{model}\n{task}\n{text}".encode("utf-8")).hexdigest()


def _cache_get(keys: list[str]) -> dict[str, list[float]]:
    found = {}
    with sqlite3.connect(_cache_path()) as db:
        db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)")
        for key in keys:
            row = db.execute("SELECT vector FROM vectors WHERE key = ?", (key,)).fetchone()
            if row:
                found[key] = np.frombuffer(row[0], dtype=np.float32).tolist()
    return found


def _cache_put(items: dict[str, list[float]]) -> None:
    with sqlite3.connect(_cache_path()) as db:
        db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)")
        db.executemany(
            "INSERT OR REPLACE INTO vectors (key, vector) VALUES (?, ?)",
            [(k, np.asarray(v, dtype=np.float32).tobytes()) for k, v in items.items()],
        )


def _embed_cached(texts: list[str], model: str, task: str, embed_fn) -> list[list[float]]:
    """Return a vector for each text, calling embed_fn only for texts not in the cache."""
    keys = [_key(model, task, t) for t in texts]
    found = _cache_get(keys)
    missing = [i for i, k in enumerate(keys) if k not in found]
    if missing:
        new_vectors = embed_fn([texts[i] for i in missing])
        new_items = {keys[i]: [float(x) for x in v] for i, v in zip(missing, new_vectors)}
        _cache_put(new_items)
        found.update(new_items)
    return [found[k] for k in keys]


# ---------- Gemini ----------

def gemini_enabled() -> bool:
    return bool(config.GEMINI_API_KEY) and not config.USE_LOCAL_MODELS


def _gemini_model():
    global _gemini
    if _gemini is None:
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        _gemini = GoogleGenerativeAIEmbeddings(
            model=config.EMBED_MODEL, google_api_key=config.GEMINI_API_KEY
        )
    return _gemini


def _is_rate_limit(error: Exception) -> bool:
    message = str(error)
    return "429" in message or "RESOURCE_EXHAUSTED" in message


def _gemini_call(texts: list[str], task: str) -> list[list[float]]:
    """Embed texts with Gemini, retrying on rate limits. Raises if it still fails."""
    model = _gemini_model()
    vectors = []
    for start in range(0, len(texts), GEMINI_BATCH_SIZE):
        batch = texts[start:start + GEMINI_BATCH_SIZE]
        for attempt in range(len(RETRY_WAITS) + 1):
            try:
                if task == "RETRIEVAL_QUERY":
                    vectors.extend(model.embed_query(t, task_type=task) for t in batch)
                else:
                    vectors.extend(model.embed_documents(batch, task_type=task))
                break
            except Exception as error:
                if attempt < len(RETRY_WAITS) and _is_rate_limit(error):
                    time.sleep(RETRY_WAITS[attempt])
                else:
                    raise
    return vectors


def _gemini_embed(texts: list[str], task: str) -> list[list[float]] | None:
    """Gemini vectors for texts, or None if Gemini is off or fails."""
    if not gemini_enabled():
        return None
    try:
        return _embed_cached(texts, config.EMBED_MODEL, task, lambda t: _gemini_call(t, task))
    except Exception as error:
        # Never print the key: only the error type and a short message.
        print(f"[embeddings] Gemini unavailable, using local model: "
              f"{type(error).__name__}: {str(error)[:200]}")
        return None


# ---------- local ----------

def _local_model():
    global _local
    if _local is None:
        from sentence_transformers import SentenceTransformer
        _local = SentenceTransformer(LOCAL_MODEL, device="cpu")
    return _local


def _local_call(texts: list[str], prefix: str = "") -> list[list[float]]:
    vectors = _local_model().encode([prefix + t for t in texts], normalize_embeddings=True)
    return vectors.tolist()


# ---------- public functions ----------

def embed_documents(texts: list[str]) -> dict[str, list[list[float]] | None]:
    """Embed chunks for indexing with both models.

    Returns {"gemini": vectors, or None if Gemini was unavailable, "local": vectors}.
    """
    if not texts:
        return {"gemini": [] if gemini_enabled() else None, "local": []}
    return {
        "gemini": _gemini_embed(texts, "RETRIEVAL_DOCUMENT"),
        "local": _embed_cached(texts, LOCAL_MODEL, "document", _local_call),
    }


def embed_query(text: str) -> tuple[list[float], str]:
    """Embed a question. Returns (vector, "gemini") or (vector, "local")."""
    vectors = _gemini_embed([text], "RETRIEVAL_QUERY")
    if vectors is not None:
        return vectors[0], "gemini"
    vector = _embed_cached(
        [text], LOCAL_MODEL, "query", lambda t: _local_call(t, LOCAL_QUERY_PREFIX)
    )[0]
    return vector, "local"
