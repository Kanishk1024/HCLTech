import inspect
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from policyqa import config
from policyqa.retrieval import api, index
from policyqa.retrieval import search as search_module
from policyqa.retrieval import stub_registry
from policyqa.retrieval.embeddings import embed_query
from policyqa.schemas import Chunk
from tests.test_search import CHUNKS, DEADLINE, DOCS, HR

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(config, "CHROMA_DIR", tmp_path / "chroma")
    monkeypatch.setattr(config, "USE_LOCAL_MODELS", True)
    monkeypatch.setattr(search_module, "registry", stub_registry)
    stub_registry.load(DOCS, [])  # documents known, nothing indexed yet


def params(fn):
    return [(p.name, p.default) for p in inspect.signature(fn).parameters.values()]


def test_signatures_match_contract():
    empty = inspect.Parameter.empty
    assert params(api.index_chunks) == [("chunks", empty)]
    assert params(api.delete_document) == [("doc_id", empty)]
    assert params(api.search) == [("query", empty), ("user", empty), ("k", 6),
                                  ("include_superseded", False), ("doc_ids", None)]


def test_index_chunks_returns_count():
    assert api.index_chunks(CHUNKS) == 10
    assert index.count("local") == 10


def test_titles_come_from_registry():
    api.index_chunks(CHUNKS)
    meta = index._collection("local").get(ids=["leave#000"], include=["metadatas"])["metadatas"][0]
    assert meta["title"] == "PTO and Leave Policy"


def test_unknown_document_still_indexed():
    orphan = Chunk(chunk_id="ghost#000", doc_id="ghost", section="1. Intro", page=1, text="Orphan text.")
    assert api.index_chunks([orphan]) == 1
    meta = index._collection("local").get(ids=["ghost#000"], include=["metadatas"])["metadatas"][0]
    assert meta["title"] == ""


def test_delete_document():
    stub_registry.load(DOCS, CHUNKS)
    api.delete_document("leave")
    assert index.count("local") == 8
    # The registry still lists the document, but its chunks are gone from vector search.
    vector, model = embed_query("sick leave days")
    vector_hits = index.query(vector, model, ["leave"])
    assert vector_hits == []


def test_search_through_api_matches_module():
    stub_registry.load(DOCS, CHUNKS)
    via_api = [p.chunk.chunk_id for p in api.search(DEADLINE, HR)]
    direct = [p.chunk.chunk_id for p in search_module.search(DEADLINE, HR)]
    assert via_api == direct and via_api


FAKE_INGEST = '''
from policyqa.retrieval.api import index_chunks   # top-level import, like Person 1 may write
MARKER = "real ingest"
def searchable_doc_ids(user, include_superseded=False): return []
def get_chunks(doc_id): return []
def get_document(doc_id): raise KeyError(doc_id)
'''

CHECK = '''
import sys
sys.path.insert(0, sys.argv[1])
order = sys.argv[2]
if order == "ingest_first":
    import policyqa.ingest.api
    import policyqa.retrieval.api
else:
    import policyqa.retrieval.api
    import policyqa.ingest.api
from policyqa.retrieval import search
print(getattr(search._registry(), "MARKER", "stub"))
'''


@pytest.mark.parametrize("order", ["ingest_first", "retrieval_first"])
def test_no_circular_import(tmp_path, order):
    copy = tmp_path / "repo"
    shutil.copytree(ROOT / "policyqa", copy / "policyqa",
                    ignore=shutil.ignore_patterns("__pycache__", "ingest"))
    (copy / "policyqa" / "ingest").mkdir()
    (copy / "policyqa" / "ingest" / "__init__.py").write_text("")
    (copy / "policyqa" / "ingest" / "api.py").write_text(FAKE_INGEST)

    result = subprocess.run([sys.executable, "-I", "-c", CHECK, str(copy), order],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().splitlines()[-1] == "real ingest"
