import pytest

from policyqa import config
from policyqa.retrieval import search as search_module
from policyqa.retrieval import stub_registry
from policyqa.retrieval.search import retrieve, search, tokenize
from policyqa.schemas import Chunk, DocumentRecord, User

HAS_KEY = bool(config.GEMINI_API_KEY)


def doc(doc_id, title, department, status="current", visibility="everyone", family=None):
    return DocumentRecord(
        doc_id=doc_id, family_id=family or doc_id, title=title, department=department,
        visibility=visibility, status=status, source_file=f"{doc_id}.pdf", file_hash=doc_id,
        uploaded_by="admin", uploaded_at="2026-12-07T00:00:00",
    )


DOCS = [
    doc("exp_v1", "Expense Reimbursement Policy", "Finance", status="superseded", family="ACME-FIN-001"),
    doc("exp_v2", "Expense Reimbursement Policy", "Finance", family="ACME-FIN-001"),
    doc("leave", "PTO and Leave Policy", "HR"),
    doc("security", "Information Security Policy", "IT"),
    doc("budget", "Finance Budget Approval SOP", "Finance", visibility="department_only"),
]

CHUNKS = [
    Chunk(chunk_id="exp_v1#000", doc_id="exp_v1", section="2. General Principles", page=1,
          text="Policy ID: ACME-FIN-001. Reimbursement requests must be submitted within 30 calendar days of incurring the expense."),
    Chunk(chunk_id="exp_v1#001", doc_id="exp_v1", section="3. Approval Thresholds", page=1,
          text="Up to $100 | Direct manager\nOver $2,500 | VP of Finance + CFO"),
    Chunk(chunk_id="exp_v2#000", doc_id="exp_v2", section="2. General Principles", page=1,
          text="Policy ID: ACME-FIN-001. Reimbursement requests must be submitted within 45 calendar days of incurring the expense."),
    Chunk(chunk_id="exp_v2#001", doc_id="exp_v2", section="3. Approval Thresholds", page=1,
          text="Up to $100 | Direct manager\nOver $2,500 | VP of Finance + CFO"),
    Chunk(chunk_id="leave#000", doc_id="leave", section="2. Annual Leave", page=1,
          text="Full-time employees accrue 20 days of paid time off per calendar year."),
    Chunk(chunk_id="leave#001", doc_id="leave", section="3. Sick Leave", page=2,
          text="Employees receive 10 days of paid sick leave each year."),
    Chunk(chunk_id="security#000", doc_id="security", section="4. Passwords", page=2,
          text="Passwords must be at least 14 characters and changed every 90 days."),
    Chunk(chunk_id="security#001", doc_id="security", section="5. Incident Reporting", page=3,
          text="Report suspected security incidents to the IT service desk within 1 hour."),
    Chunk(chunk_id="budget#000", doc_id="budget", section="1. Annual Budget", page=1,
          text="The confidential annual operating budget for 2026 is 48 million dollars."),
    Chunk(chunk_id="budget#001", doc_id="budget", section="2. Budget Changes", page=1,
          text="Budget changes above 5 percent require CFO sign-off."),
]

HR = User(user_id="hr_employee", name="HR Employee", department="HR", role="employee")
FINANCE = User(user_id="finance_employee", name="Finance Employee", department="Finance", role="employee")
ADMIN = User(user_id="admin", name="Administrator", department="General", role="admin")

DEADLINE = "When must expense reimbursement requests be submitted?"


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", True)
    monkeypatch.setattr(search_module, "registry", stub_registry)
    stub_registry.load(DOCS, CHUNKS)


def ids(passages):
    return [p.chunk.chunk_id for p in passages]


def test_tokenizer_keeps_ids_and_amounts():
    assert tokenize("Policy ACME-FIN-001 over $2,500 in section 4.1") == [
        "policy", "acme-fin-001", "over", "$2,500", "in", "section", "4.1"]


def test_right_chunk_near_top():
    results = search(DEADLINE, HR)
    assert "exp_v2#000" in ids(results)[:3]
    assert all(p.doc.doc_id != "exp_v1" for p in results)


def test_policy_id_found_by_keyword():
    results = search("ACME-FIN-001", HR)
    assert results[0].doc.family_id == "ACME-FIN-001"


def test_restricted_document_blocked():
    copied = CHUNKS[8].text  # the budget text, word for word
    assert all(p.doc.doc_id != "budget" for p in search(copied, HR))
    assert search(copied, FINANCE)[0].chunk.chunk_id == "budget#000"
    assert search(copied, ADMIN)[0].chunk.chunk_id == "budget#000"


def test_superseded_only_when_asked():
    assert all(p.doc.status != "superseded" for p in search(DEADLINE, HR, k=10))
    assert "exp_v1#000" in ids(search(DEADLINE, HR, k=10, include_superseded=True))


def test_doc_ids_only_narrow():
    assert {p.doc.doc_id for p in search(DEADLINE, HR, doc_ids=["exp_v2"])} == {"exp_v2"}
    assert search(CHUNKS[8].text, HR, doc_ids=["budget"]) == []


def test_nonsense_question_scores_low():
    real = search(DEADLINE, HR)[0].score
    nonsense = search("What is the airspeed of an unladen swallow?", HR)
    assert real > 0.5
    assert not nonsense or nonsense[0].score < 0.1


def test_result_shape():
    results = search(DEADLINE, ADMIN, k=4)
    assert 0 < len(results) <= 4
    scores = [p.score for p in results]
    assert all(0.0 <= s <= 1.0 for s in scores)
    assert scores == sorted(scores, reverse=True)
    assert [p.rank for p in results] == list(range(1, len(results) + 1))
    assert all(p.doc.doc_id == p.chunk.doc_id for p in results)


def test_no_allowed_documents_calls_no_model(monkeypatch):
    stub_registry.load([DOCS[4]], [CHUNKS[8], CHUNKS[9]])  # only the restricted budget SOP

    def must_not_run(*args, **kwargs):
        raise AssertionError("no model should be called")

    monkeypatch.setattr(search_module, "embed_query", must_not_run)
    assert search(DEADLINE, HR) == []


def test_comparison_switches_work():
    allowed = ["exp_v2", "leave", "security"]
    for keywords, rerank in [(False, False), (True, False), (True, True)]:
        results = retrieve(DEADLINE, allowed, k=3, use_keywords=keywords, use_rerank=rerank)
        assert results and results[0].score <= 1.0


@pytest.mark.skipif(not HAS_KEY, reason="GEMINI_API_KEY is not set in .env")
def test_right_chunk_with_gemini(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", False)
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "chroma_gemini")
    stub_registry.load(DOCS, CHUNKS)
    results = search(DEADLINE, HR)
    assert "exp_v2#000" in ids(results)[:3]
    assert all(p.doc.doc_id not in ("exp_v1", "budget") for p in results)
