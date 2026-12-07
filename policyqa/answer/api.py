"""The two functions other people call. Signatures are fixed by the shared contract.

answer_question:
  question + user
    -> passages = search(question, user)      Person 2
    -> evidence check (code)                  abstain / clarify / continue, plus warnings
    -> generate (model)                       claims, each with a chunk ID and an exact quote
    -> citation check (code)                  drop claims that cannot be verified
    -> AnswerResult
"""
import logging
import time

from policyqa.answer import citations, deps, evidence, generate
from policyqa.answer.compare import compare_documents  # noqa: F401  (part of this module's API)
from policyqa.answer.llm import ModelUnavailable
from policyqa.schemas import AnswerResult, DocumentRecord, Passage, User

log = logging.getLogger(__name__)

MODEL_UNREACHABLE_TEXT = ("The answer model could not be reached, so no answer can be given right now. "
                          "Please try again later or ask the policy owner.")
ERROR_TEXT = ("Something went wrong while answering, so no answer can be given. "
              "Please try again later or ask the policy owner.")


def answer_question(question: str, user: User) -> AnswerResult:
    """Always returns an AnswerResult. Never raises, and never answers without verified citations."""
    start = time.perf_counter()
    passages: list[Passage] = []
    try:
        include_old = evidence.wants_old_version(question)
        passages = deps.search(question, user, k=6, include_superseded=include_old)
        result = answer_from_passages(question, user, passages)
    except ModelUnavailable:
        result = AnswerResult(decision="abstain", answer=MODEL_UNREACHABLE_TEXT)
    except Exception:
        log.exception("answer_question failed")
        result = AnswerResult(decision="abstain", answer=ERROR_TEXT)

    result.passages = passages              # in every case, for the app and the audit log
    result.prompt_version = generate.PROMPT_VERSION
    result.latency_ms = int((time.perf_counter() - start) * 1000)
    return result


def answer_from_passages(question: str, user: User, passages: list[Passage]) -> AnswerResult:
    checked = evidence.check_evidence(question, passages,
                                      current_version_of=lambda doc: current_version(doc, user))
    if checked.decision == "abstain":
        return AnswerResult(decision="abstain", answer=checked.message, warnings=checked.warnings)
    if checked.decision == "clarify":
        return AnswerResult(decision="clarify", answer=checked.clarifying_question,
                            clarifying_question=checked.clarifying_question)

    model_answer, model_name = generate.generate_answer(question, checked.passages)
    result = citations.build_result(model_answer, checked.passages, checked.warnings)
    result.model = model_name
    return result


def current_version(doc: DocumentRecord, user: User) -> DocumentRecord | None:
    for version in deps.list_versions(doc.family_id, user):
        if version.status == "current":
            return version
    return None
