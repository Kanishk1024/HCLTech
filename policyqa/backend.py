"""The one place where the app and the evaluation pick up the other three people's functions.

Uses the real modules by default. Set USE_STUBS=1 in .env to use the stand-ins in policyqa/stubs.py.
"""
import os

from policyqa import config  # noqa: F401  (loads .env before USE_STUBS is read)

USING_STUBS = os.getenv("USE_STUBS", "0").strip() == "1"

if USING_STUBS:
    from policyqa.stubs import (answer_question, approve_document, compare_documents, get_chunks, get_document,
                                ingest_file, list_documents, preview_metadata)
else:
    from policyqa.answer.api import answer_question, compare_documents
    from policyqa.ingest.api import (approve_document, get_chunks, get_document, ingest_file, list_documents,
                                     preview_metadata)
