"""Citation check: runs AFTER the model, on every claim. Plain code, no model.

A claim is kept only if:
  1. its chunk_id is one of the passages that were sent to the model,
  2. its quote appears in that chunk (after normalising case, spaces, quote marks and dashes),
  3. every number in the claim's text also appears in the quote.
Then build_result decides between answer, answer_with_warning and abstain.
"""
import re

from policyqa.answer.generate import ModelAnswer
from policyqa.schemas import AnswerResult, Chunk, Citation, Claim, DocumentRecord, Passage

MIN_QUOTE_WORDS = 3   # a one- or two-word quote proves nothing

QUOTE_MARKS = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "„": '"', "″": '"',
}
DASHES = "‐‑‒–—―−"


def normalise(text: str) -> str:
    text = text.lower().replace(" ", " ")
    for fancy, plain in QUOTE_MARKS.items():
        text = text.replace(fancy, plain)
    for dash in DASHES:
        text = text.replace(dash, "-")
    return " ".join(text.split())


def quote_in_text(quote: str, text: str) -> bool:
    """True if the quote appears word for word in the text. Surrounding quote marks and a final full stop are ignored."""
    q = normalise(quote).strip(" \"'").rstrip(".")
    if len(q.split()) < MIN_QUOTE_WORDS:
        return False
    return q in normalise(text)


def numbers_in(text: str) -> set[float]:
    """All numbers in the text as values, so '$25' and '$25.00' match, and '1,000' matches '1000'."""
    return {float(n.replace(",", "")) for n in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", text)}


def numbers_supported(claim_text: str, quote: str) -> bool:
    return numbers_in(claim_text) <= numbers_in(quote)


def make_citation(chunk: Chunk, doc: DocumentRecord, quote: str) -> Citation:
    return Citation(
        chunk_id=chunk.chunk_id,
        doc_id=doc.doc_id,
        title=doc.title,
        version_label=doc.version_label,
        effective_date=doc.effective_date,
        section=chunk.section,
        page=chunk.page,
        quote=quote.strip(),
    )


def check_claims(model_answer: ModelAnswer, passages: list[Passage]) -> tuple[list[Claim], list[str]]:
    """Return the claims that pass all three checks, and a reason for each dropped claim."""
    sent = {p.chunk.chunk_id: p for p in passages}
    kept, dropped = [], []
    for claim in model_answer.claims:
        passage = sent.get(claim.chunk_id)
        if passage is None:
            dropped.append(f"cites {claim.chunk_id}, which was not one of the retrieved passages")
            continue
        if not quote_in_text(claim.quote, passage.chunk.text):
            dropped.append(f"quote not found in {claim.chunk_id}")
            continue
        if not numbers_supported(claim.text, claim.quote):
            dropped.append(f"a number in the claim is not in the quote from {claim.chunk_id}")
            continue
        kept.append(Claim(text=claim.text.strip(),
                          citations=[make_citation(passage.chunk, passage.doc, claim.quote)]))
    return kept, dropped


def abstain_text(missing: str) -> str:
    text = "The supplied documents do not establish that."
    if missing.strip():
        text += " Missing: " + missing.strip().rstrip(".") + "."
    return text + " Please check the relevant policy or ask the policy owner."


def build_result(model_answer: ModelAnswer, passages: list[Passage], warnings: list[str]) -> AnswerResult:
    """Apply the decision table. The answer text is built from verified claims only."""
    warnings = list(warnings)

    if not model_answer.supported:
        return AnswerResult(decision="abstain", answer=abstain_text(model_answer.missing_evidence),
                            warnings=warnings)

    claims, dropped = check_claims(model_answer, passages)
    if not claims:
        return AnswerResult(
            decision="abstain",
            answer="The supplied documents do not establish that. No statement in the draft answer could be "
                   "verified against the documents. Please check the relevant policy or ask the policy owner.",
            warnings=warnings,
        )

    if dropped:
        warnings.append(f"{len(dropped)} statement(s) were removed because they could not be verified "
                        "against the documents.")
    if not model_answer.passages_agree:
        note = model_answer.conflict_note.strip()
        warnings.append("The documents may disagree" + (f": {note}" if note else "."))

    answer = " ".join(f"{claim.text} [{number}]" for number, claim in enumerate(claims, start=1))
    decision = "answer_with_warning" if warnings else "answer"
    return AnswerResult(decision=decision, answer=answer, claims=claims, warnings=warnings)
