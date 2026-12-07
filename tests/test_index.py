import pytest

from policyqa import config
from policyqa.retrieval import index
from policyqa.retrieval.embeddings import embed_query
from policyqa.schemas import Chunk

HAS_KEY = bool(config.GEMINI_API_KEY)

TITLES = {
    "expense": "Expense Reimbursement Policy",
    "holiday": "Holiday Schedule",
    "budget": "Finance Budget Approval SOP",  # stands in for a restricted Finance document
}

CHUNKS = [
    Chunk(chunk_id="expense#000", doc_id="expense", section="2. General Principles", page=1,
          text="Reimbursement requests must be submitted within 30 calendar days of incurring the expense."),
    Chunk(chunk_id="expense#001", doc_id="expense", section="3. Approval Thresholds", page=1,
          text="Up to $100 | Direct manager\nOver $2,500 | VP of Finance + CFO"),
    Chunk(chunk_id="holiday#000", doc_id="holiday", section="1. Company Holidays", page=1,
          text="The office is closed on New Year's Day, Independence Day and Thanksgiving."),
    Chunk(chunk_id="holiday#001", doc_id="holiday", section="2. Floating Holidays", page=2,
          text="Each employee receives two floating holidays per calendar year."),
    Chunk(chunk_id="budget#000", doc_id="budget", section="1. Annual Budget", page=1,
          text="The confidential annual operating budget for 2026 is 48 million dollars."),
    Chunk(chunk_id="budget#001", doc_id="budget", section="2. Budget Changes", page=0,
          text="Budget changes above 5 percent require CFO sign-off."),
]

DEADLINE_QUESTION = "When must expense reimbursement requests be submitted?"
ALL_DOCS = list(TITLES)
NOT_BUDGET = ["expense", "holiday"]


@pytest.fixture(autouse=True)
def temp_storage(tmp_path, monkeypatch):
    """Every test gets its own empty storage folder and Chroma database."""
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "chroma")


@pytest.fixture
def local_only(monkeypatch):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", True)


def search(question, allowed, n=6):
    vector, model = embed_query(question)
    return index.query(vector, model, allowed, n=n)


# ---------- offline tests ----------

def test_add_chunks_local_only(local_only):
    assert index.add_chunks(CHUNKS, TITLES) == {"gemini": 0, "local": 6}
    assert index.count("local") == 6
    assert index.count("gemini") == 0


def test_adding_twice_does_not_duplicate(local_only):
    index.add_chunks(CHUNKS, TITLES)
    index.add_chunks(CHUNKS, TITLES)
    assert index.count("local") == 6


def test_right_passage_first(local_only):
    index.add_chunks(CHUNKS, TITLES)
    results = search(DEADLINE_QUESTION, ALL_DOCS)
    assert results[0][0] == "expense#000"
    scores = [s for _, s in results]
    assert scores == sorted(scores, reverse=True)


def test_access_filter_blocks_restricted_document(local_only):
    index.add_chunks(CHUNKS, TITLES)
    # The question copies the restricted text word for word.
    results = search(CHUNKS[4].text, NOT_BUDGET)
    assert results
    assert all(not cid.startswith("budget#") for cid, _ in results)
    # The same question with access returns it first.
    assert search(CHUNKS[4].text, ALL_DOCS)[0][0] == "budget#000"


def test_empty_allowed_list_returns_nothing(local_only):
    index.add_chunks(CHUNKS, TITLES)
    assert search(DEADLINE_QUESTION, []) == []


def test_delete_document(local_only):
    index.add_chunks(CHUNKS, TITLES)
    index.delete_document("holiday")
    assert index.count("local") == 4
    results = search("floating holidays", ALL_DOCS)
    assert all(not cid.startswith("holiday#") for cid, _ in results)


def test_stores_raw_text_and_metadata(local_only):
    index.add_chunks(CHUNKS, TITLES)
    stored = index._collection("local").get(ids=["expense#000"], include=["documents", "metadatas"])
    assert stored["documents"][0] == CHUNKS[0].text
    assert stored["metadatas"][0] == {
        "doc_id": "expense", "section": "2. General Principles", "page": 1,
        "title": "Expense Reimbursement Policy",
    }


def test_unknown_model_is_refused(local_only):
    with pytest.raises(ValueError):
        index.query([0.0] * 384, "other", ALL_DOCS)


def test_empty_input(local_only):
    assert index.add_chunks([], TITLES) == {"gemini": 0, "local": 0}


# ---------- tests that need a real Gemini key ----------

@pytest.mark.skipif(not HAS_KEY, reason="GEMINI_API_KEY is not set in .env")
def test_backfill_gemini(monkeypatch):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", True)
    index.add_chunks(CHUNKS, TITLES)
    assert index.count("gemini") == 0

    monkeypatch.setattr(config, "USE_LOCAL_MODELS", False)
    assert index.backfill_gemini() == 6
    assert index.count("gemini") == 6
    assert index.backfill_gemini() == 0


@pytest.mark.skipif(not HAS_KEY, reason="GEMINI_API_KEY is not set in .env")
def test_gemini_query(monkeypatch):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", False)
    assert index.add_chunks(CHUNKS, TITLES) == {"gemini": 6, "local": 6}
    vector, model = embed_query(DEADLINE_QUESTION)
    assert model == "gemini"
    results = index.query(vector, model, ALL_DOCS, n=6)
    assert results[0][0] == "expense#000"
    assert all(not cid.startswith("budget#") for cid, _ in index.query(vector, model, NOT_BUDGET))
