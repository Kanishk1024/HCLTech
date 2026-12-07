import numpy as np
import pytest

from policyqa import config
from policyqa.retrieval import embeddings as emb

HAS_KEY = bool(config.GEMINI_API_KEY)

QUESTION = "When must expense claims be submitted?"
DEADLINE = "Reimbursement requests must be submitted within 30 calendar days of incurring the expense."
HOLIDAYS = "The office is closed on New Year's Day, Independence Day and Thanksgiving."


def cosine(a, b):
    a, b = np.asarray(a), np.asarray(b)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))


@pytest.fixture(autouse=True)
def temp_cache(tmp_path, monkeypatch):
    """Every test gets its own empty cache, so nothing leaks between tests."""
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)


@pytest.fixture
def local_only(monkeypatch):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", True)


# ---------- offline tests ----------

def test_local_only_mode(local_only):
    vector, model = emb.embed_query(QUESTION)
    assert model == "local"
    assert len(vector) == 384

    docs = emb.embed_documents([DEADLINE, HOLIDAYS])
    assert docs["gemini"] is None
    assert len(docs["local"]) == 2 and len(docs["local"][0]) == 384


def test_gemini_failure_falls_back_to_local(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake-key-for-test")
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", False)

    def broken(texts, task):
        raise ConnectionError("network down")

    monkeypatch.setattr(emb, "_gemini_call", broken)

    vector, model = emb.embed_query(QUESTION)
    assert model == "local"
    assert emb.embed_documents([DEADLINE])["gemini"] is None


def test_local_question_matches_right_passage(local_only):
    q, _ = emb.embed_query(QUESTION)
    deadline, holidays = emb.embed_documents([DEADLINE, HOLIDAYS])["local"]
    assert cosine(q, deadline) > cosine(q, holidays)


def test_cache_avoids_second_call(local_only, monkeypatch):
    calls = []
    real = emb._local_call

    def counting(texts, prefix=""):
        calls.append(len(texts))
        return real(texts, prefix)

    monkeypatch.setattr(emb, "_local_call", counting)

    first = emb.embed_documents([DEADLINE, HOLIDAYS])["local"]
    second = emb.embed_documents([DEADLINE, HOLIDAYS])["local"]
    assert calls == [2]
    assert np.allclose(first, second, atol=1e-6)

    # Only the new text is sent to the model.
    emb.embed_documents([DEADLINE, "A brand new sentence."])
    assert calls == [2, 1]


def test_empty_input(local_only, monkeypatch):
    def must_not_run(*args, **kwargs):
        raise AssertionError("model should not be called")

    monkeypatch.setattr(emb, "_local_call", must_not_run)
    assert emb.embed_documents([]) == {"gemini": None, "local": []}


# ---------- tests that need a real Gemini key ----------

@pytest.mark.skipif(not HAS_KEY, reason="GEMINI_API_KEY is not set in .env")
def test_gemini_vectors(monkeypatch):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", False)
    vector, model = emb.embed_query(QUESTION)
    assert model == "gemini"
    assert len(vector) == 3072
    docs = emb.embed_documents([DEADLINE])
    assert len(docs["gemini"][0]) == 3072


@pytest.mark.skipif(not HAS_KEY, reason="GEMINI_API_KEY is not set in .env")
def test_gemini_question_matches_right_passage(monkeypatch):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", False)
    q, model = emb.embed_query(QUESTION)
    assert model == "gemini"
    deadline, holidays = emb.embed_documents([DEADLINE, HOLIDAYS])["gemini"]
    assert cosine(q, deadline) > cosine(q, holidays)
