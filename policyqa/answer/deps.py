"""The functions this module needs from Person 1 (ingest) and Person 2 (retrieval).

Uses the real functions when their modules exist, and the stubs in stubs.py until then.
Everything in policyqa/answer/ calls them as deps.search(...), deps.get_chunks(...) and so on,
so tests can replace them and the stubs are easy to remove later.
"""
import logging

log = logging.getLogger(__name__)

try:
    from policyqa.retrieval.api import search
except ModuleNotFoundError as error:
    if error.name not in ("policyqa.retrieval", "policyqa.retrieval.api"):
        raise  # their module exists but is missing a package: show the real error
    log.warning("policyqa.retrieval.api not found: using the stub search")
    from policyqa.answer.stubs import search

try:
    from policyqa.ingest.api import get_chunks, get_document, list_documents, list_versions
except ModuleNotFoundError as error:
    if error.name not in ("policyqa.ingest", "policyqa.ingest.api"):
        raise
    log.warning("policyqa.ingest.api not found: using the stub registry")
    from policyqa.answer.stubs import get_chunks, get_document, list_documents, list_versions

__all__ = ["search", "get_chunks", "get_document", "list_documents", "list_versions"]
