"""Evidence check: runs BEFORE any model call. Plain code, no model.

Four checks, in this order:
  1. Enough evidence?   no passages, or best score below abstain_score() -> abstain
  2. Clear enough?      3+ policy families tied near the top, question names none -> clarify
  3. Version status     warn on unknown or superseded documents
  4. Disagreement       warn when two documents give different numbers for the same thing
"""
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from policyqa import config
from policyqa.schemas import DocumentRecord, Passage

NO_EVIDENCE_TEXT = (
    "The supplied documents do not establish that. No passage matched the question closely enough "
    "to answer it. Please check the relevant policy or ask the policy owner."
)

DEFAULT_ABSTAIN_SCORE = 0.35  # used only if config.py does not define ABSTAIN_SCORE


def abstain_score() -> float:
    """Below this best search score we abstain. config.ABSTAIN_SCORE (Person 4's file) wins if it exists."""
    return getattr(config, "ABSTAIN_SCORE", DEFAULT_ABSTAIN_SCORE)


CLARIFY_SCORE_GAP = 0.1   # families whose best score is within this of the top count as tied
CLARIFY_MIN_FAMILIES = 3
CONFLICT_TOP_N = 4        # how many top passages the disagreement check compares

# Words in titles that do not identify a particular policy.
GENERIC_TITLE_WORDS = {
    "acme", "corp", "policy", "policies", "guide", "quick", "handbook", "employee", "employees",
    "general", "standard", "standards", "procedure", "procedures", "manual", "stub",
}

# Common words ignored when deciding whether two sentences talk about the same thing.
STOPWORDS = {
    "that", "this", "with", "from", "must", "will", "shall", "should", "have", "been", "which",
    "their", "there", "within", "after", "before", "more", "less", "than", "into", "upon", "each",
    "days", "calendar", "business", "working", "weeks", "months", "years", "hours", "percent",
    "policy", "employee", "employees", "acme", "corp", "date",
}

OLD_VERSION_PATTERNS = [
    r"\bprevious (version|policy)\b",
    r"\bold(er)? (version|policy)\b",
    r"\bearlier version\b",
    r"\bbefore the (change|update|revision)\b",
    r"\bsuperseded\b",
    r"\bversion\s*\d+(\.\d+)*\b",
    r"\bv\d+(\.\d+)*\b",
]

# A number with its unit: "$500", "$1,000.00", "45 calendar days", "15 days", "10%".
NUMBER_WITH_UNIT = re.compile(
    r"\$\s?(?P<amount>\d[\d,]*(?:\.\d+)?)"
    r"|(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit>(?:(?:calendar|business|working)\s+)?days?\b|weeks?\b|months?\b|years?\b|hours?\b|%|percent\b)",
    re.IGNORECASE,
)


@dataclass
class EvidenceResult:
    decision: str                       # "continue", "abstain" or "clarify"
    passages: list[Passage]             # the passages allowed into the prompt
    warnings: list[str] = field(default_factory=list)
    clarifying_question: Optional[str] = None
    message: str = ""                   # the answer text when abstaining


def describe_version(doc: DocumentRecord) -> str:
    """'v2, effective 2026-01-01' or 'version not stated, effective 2026-01-01'. Never invents a value."""
    version = doc.version_label or "version not stated"
    date = f"effective {doc.effective_date}" if doc.effective_date else "effective date not stated"
    return f"{version}, {date}"


def wants_old_version(question: str) -> bool:
    """True when the question asks about an older version, so search should include superseded documents."""
    q = question.lower()
    return any(re.search(pattern, q) for pattern in OLD_VERSION_PATTERNS)


# ---------- check 1: enough evidence ----------

def has_enough_evidence(passages: list[Passage]) -> bool:
    return bool(passages) and max(p.score for p in passages) >= abstain_score()


def usable_passages(passages: list[Passage]) -> list[Passage]:
    """Passages scoring below half the threshold never go into the prompt."""
    keep = [p for p in passages if p.score >= abstain_score() / 2]
    return sorted(keep, key=lambda p: p.rank)


# ---------- check 2: clear enough ----------

def title_keywords(title: str) -> set[str]:
    words = re.findall(r"[a-z]+", title.lower())
    return {w for w in words if len(w) >= 4 and w not in GENERIC_TITLE_WORDS}


def mentions_doc(question: str, doc: DocumentRecord) -> bool:
    """Does the question name this policy? Matches the policy ID or the start of a title word."""
    q = question.lower()
    if doc.family_id and doc.family_id.lower() in q:
        return True
    # The first 5 letters, so "expenses" in the question matches "expense" in the title.
    return any(word[:5] in q for word in title_keywords(doc.title))


def clarifying_question(question: str, passages: list[Passage]) -> Optional[str]:
    """A clarifying question if the top passages come from 3+ tied families and the question names none."""
    if not passages:
        return None
    best_per_family: dict[str, Passage] = {}
    for p in passages:
        current = best_per_family.get(p.doc.family_id)
        if current is None or p.score > current.score:
            best_per_family[p.doc.family_id] = p

    top_score = max(p.score for p in best_per_family.values())
    tied = [p for p in best_per_family.values() if p.score >= top_score - CLARIFY_SCORE_GAP]
    if len(tied) < CLARIFY_MIN_FAMILIES:
        return None

    named = [p for p in tied if mentions_doc(question, p.doc)]
    if len(named) == 1:
        return None  # the question names exactly one of them, so it is clear enough

    titles = [p.doc.title for p in sorted(tied, key=lambda p: -p.score)]
    listed = ", ".join(titles[:-1]) + " and " + titles[-1]
    return f"Your question matches several policies: {listed}. Which policy do you mean?"


# ---------- check 3: version status ----------

def version_warnings(passages: list[Passage],
                     current_version_of: Optional[Callable[[DocumentRecord], Optional[DocumentRecord]]]) -> list[str]:
    warnings, seen = [], set()
    for p in passages:
        doc = p.doc
        if doc.doc_id in seen:
            continue
        seen.add(doc.doc_id)
        if doc.status == "unknown":
            warnings.append(f"The version status of {doc.title} is unknown.")
        elif doc.status == "superseded":
            current = current_version_of(doc) if current_version_of else None
            if current is not None:
                warnings.append(
                    f"{doc.title} ({describe_version(doc)}) has been superseded. "
                    f"The current version is {current.title} ({describe_version(current)})."
                )
            else:
                warnings.append(
                    f"{doc.title} ({describe_version(doc)}) has been superseded, "
                    "and the current version could not be found."
                )
    return warnings


# ---------- check 4: disagreement ----------

def split_sentences(text: str) -> list[str]:
    flat = " ".join(text.split())
    return [s for s in re.split(r"(?<=[.!?;])\s+", flat) if s]


def content_words(sentence: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", sentence.lower()) if w not in STOPWORDS}


def base_unit(match: re.Match) -> str:
    if match.group("amount"):
        return "dollars"
    unit = match.group("unit").lower()
    for name in ("day", "week", "month", "year", "hour"):
        if name in unit:
            return name + "s"
    return "percent"


def numbers_with_units(text: str) -> list[dict]:
    """Every number with a unit in the text, with the sentence it came from."""
    found = []
    for sentence in split_sentences(text):
        for match in NUMBER_WITH_UNIT.finditer(sentence):
            raw_number = match.group("amount") or match.group("num")
            found.append({
                "value": float(raw_number.replace(",", "")),
                "unit": base_unit(match),
                "raw": match.group(0).strip(),
                "words": content_words(sentence),
            })
    return found


def conflict_warnings(passages: list[Passage]) -> list[str]:
    """Different documents giving different values, in the same unit, in sentences about the same thing.

    'About the same thing' means the two sentences share at least two content words.
    Two versions of one policy (same family) are not a conflict.
    """
    warnings, seen = [], set()
    facts = [(p, fact) for p in passages for fact in numbers_with_units(p.chunk.text)]
    for i, (p_a, a) in enumerate(facts):
        for p_b, b in facts[i + 1:]:
            if p_a.doc.family_id == p_b.doc.family_id:
                continue
            if a["unit"] != b["unit"] or a["value"] == b["value"]:
                continue
            if len(a["words"] & b["words"]) < 2:
                continue
            key = (frozenset((p_a.doc.doc_id, p_b.doc.doc_id)), a["unit"])
            if key in seen:
                continue
            seen.add(key)
            warnings.append(
                f'Possible conflict: {p_a.doc.title} says "{a["raw"]}" but {p_b.doc.title} says "{b["raw"]}". '
                "Check with the policy owner which one applies."
            )
    return warnings


# ---------- all four, in order ----------

def check_evidence(question: str, passages: list[Passage],
                   current_version_of: Optional[Callable[[DocumentRecord], Optional[DocumentRecord]]] = None,
                   ) -> EvidenceResult:
    if not has_enough_evidence(passages):
        return EvidenceResult(decision="abstain", passages=[], message=NO_EVIDENCE_TEXT)

    usable = usable_passages(passages)

    question_back = clarifying_question(question, usable)
    if question_back:
        return EvidenceResult(decision="clarify", passages=usable, clarifying_question=question_back)

    warnings = version_warnings(usable, current_version_of)
    warnings += conflict_warnings(usable[:CONFLICT_TOP_N])
    return EvidenceResult(decision="continue", passages=usable, warnings=warnings)
