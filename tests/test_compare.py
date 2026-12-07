import pytest

from policyqa import config
from policyqa.retrieval import compare
from policyqa.retrieval import search as search_module
from policyqa.retrieval import stub_registry
from policyqa.schemas import Chunk, Passage


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", True)
    monkeypatch.setattr(search_module, "registry", stub_registry)
    stub_registry.load(stub_registry.DEMO_DOCS, stub_registry.DEMO_CHUNKS)


def passage(doc_id, section, rank):
    doc = next(d for d in stub_registry.DEMO_DOCS if d.doc_id == doc_id)
    chunk = Chunk(chunk_id=f"{doc_id}#{rank}", doc_id=doc_id, section=section, page=1, text="x")
    return Passage(chunk=chunk, doc=doc, score=1.0 / rank, rank=rank)


def test_hit_counting():
    passages = [passage("leave", "3. Sick Leave", 1), passage("exp_v2", "2. General Principles", 2)]
    assert compare.first_hit_rank(passages, "ACME-FIN-001", "2 general principles") == 2
    assert compare.first_hit_rank(passages, "ACME-FIN-001", "3. Approval Thresholds") is None


def test_split_questions():
    answerable, unanswerable = compare.split_questions([
        {"question": "a", "expected_family": "f", "expected_section": "1. S"},
        {"question": "b", "type": "unanswerable"},
        {"question": "c", "type": "restricted", "expected_family": "f", "expected_section": "1. S"},
    ])
    assert [q["question"] for q in answerable] == ["a"]
    assert [q["question"] for q in unanswerable] == ["b"]


def test_run_on_demo_data():
    result = compare.run(compare.DEMO_QUESTIONS)
    assert result["n_answerable"] == 8 and result["n_unanswerable"] == 3
    reranked = result["settings"]["Hybrid + rerank"]
    assert reranked["hit@5"] == 8
    assert min(reranked["top_scores"]) > max(reranked["unanswerable_top_scores"])
    text = compare.report(result, "demo")
    assert "| Hybrid + rerank |" in text and "Reranker score gap" in text
