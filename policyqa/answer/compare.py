"""Clause comparison, in two modes.

Two versions of one policy (same family_id, or no topic given):
  sections are matched and diffed in code; the model only summarises each diff,
  and its quotes are checked. Added and removed sections are reported by code alone.
Two different documents on a topic:
  search each document for the topic, ask the model what each says, check both quotes.
"""
import difflib
import re
from dataclasses import dataclass, field

from policyqa import config
from policyqa.answer import deps, generate, llm
from policyqa.answer.citations import make_citation, normalise, numbers_supported, quote_in_text
from policyqa.answer.evidence import describe_version
from policyqa.permissions import can_read
from policyqa.schemas import Chunk, Citation, ComparisonResult, Difference, DocumentRecord, Passage, User

TITLE_MATCH_RATIO = 0.6
MAX_LINES_IN_FALLBACK = 3
SECTION_HEADING = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?\s*(.*)$")


@dataclass
class Section:
    heading: str                 # "3. Approval Thresholds", or "" if the file has no headings
    chunks: list[Chunk] = field(default_factory=list)

    @property
    def number(self) -> str:
        match = SECTION_HEADING.match(self.heading)
        return match.group(1) if match else ""

    @property
    def title(self) -> str:
        match = SECTION_HEADING.match(self.heading)
        return normalise(match.group(2) if match else self.heading)

    @property
    def text(self) -> str:
        return "\n".join(chunk.text for chunk in self.chunks)


def compare_documents(doc_id_a: str, doc_id_b: str, user: User,
                      topic: str | None = None) -> ComparisonResult:
    doc_a = deps.get_document(doc_id_a)
    doc_b = deps.get_document(doc_id_b)
    if not (can_read(user, doc_a) and can_read(user, doc_b)):
        # Do not say which document, so the message leaks nothing about a restricted one.
        raise PermissionError("You do not have access to one of these documents.")

    if topic is None or doc_a.family_id == doc_b.family_id:
        return compare_versions(doc_a, doc_b)
    return compare_on_topic(doc_a, doc_b, topic, user)


# ---------- mode 1: two versions of one policy ----------

def group_by_section(chunks: list[Chunk]) -> list[Section]:
    sections: dict[str, Section] = {}
    for chunk in sorted(chunks, key=lambda c: c.chunk_id):
        sections.setdefault(chunk.section, Section(heading=chunk.section)).chunks.append(chunk)
    return list(sections.values())


def match_sections(a: list[Section], b: list[Section]):
    """Pair sections by number and title first, then leftovers by title similarity."""
    pairs, left_a, left_b = [], [], list(b)
    for sa in a:
        same = next((sb for sb in left_b if sb.number == sa.number and sb.title == sa.title), None)
        if same:
            pairs.append((sa, same))
            left_b.remove(same)
        else:
            left_a.append(sa)

    only_a = []
    for sa in left_a:
        scored = [(difflib.SequenceMatcher(None, sa.title, sb.title).ratio(), sb) for sb in left_b]
        best = max(scored, key=lambda pair: pair[0], default=(0.0, None))
        if best[1] is not None and best[0] >= TITLE_MATCH_RATIO:
            pairs.append((sa, best[1]))
            left_b.remove(best[1])
        else:
            only_a.append(sa)
    return pairs, only_a, left_b


def changed_lines(text_a: str, text_b: str) -> tuple[list[str], list[str]]:
    lines_a = [line.strip() for line in text_a.splitlines() if line.strip()]
    lines_b = [line.strip() for line in text_b.splitlines() if line.strip()]
    removed, added = [], []
    for line in difflib.ndiff(lines_a, lines_b):
        if line.startswith("- "):
            removed.append(line[2:])
        elif line.startswith("+ "):
            added.append(line[2:])
    return removed, added


def cite_in_section(section: Section, doc: DocumentRecord, quote: str) -> Citation | None:
    for chunk in section.chunks:
        if quote_in_text(quote, chunk.text):
            return make_citation(chunk, doc, quote)
    return None


def first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def section_name(section: Section) -> str:
    return section.heading or "(no section headings)"


def summarise_change(sa: Section, sb: Section, doc_a: DocumentRecord, doc_b: DocumentRecord,
                     removed: list[str], added: list[str]) -> Difference:
    """Ask the model for a one-sentence summary of the diff. If it fails any check, show the raw lines."""
    try:
        reply, _ = llm.call_structured(generate.DiffSummary,
                                       generate.diff_messages(section_name(sb), removed, added))
        cit_a = cite_in_section(sa, doc_a, reply.quote_a) if reply.quote_a.strip() else None
        cit_b = cite_in_section(sb, doc_b, reply.quote_b) if reply.quote_b.strip() else None
        quotes_ok = (cit_a is not None or not removed) and (cit_b is not None or not added)
        numbers_ok = numbers_supported(reply.summary, reply.quote_a + " " + reply.quote_b)
        if quotes_ok and numbers_ok and reply.summary.strip():
            return Difference(section=section_name(sb), change="changed", summary=reply.summary.strip(),
                              citation_a=cit_a, citation_b=cit_b)
    except Exception:
        pass  # model unreachable or reply unusable: fall back to the raw lines below

    before = " / ".join(removed[:MAX_LINES_IN_FALLBACK]) or "(nothing)"
    after = " / ".join(added[:MAX_LINES_IN_FALLBACK]) or "(nothing)"
    return Difference(
        section=section_name(sb), change="changed",
        summary=f"Changed lines. Before: {before} After: {after}",
        citation_a=cite_in_section(sa, doc_a, removed[0]) if removed else None,
        citation_b=cite_in_section(sb, doc_b, added[0]) if added else None,
    )


def compare_versions(doc_a: DocumentRecord, doc_b: DocumentRecord) -> ComparisonResult:
    sections_a = group_by_section(deps.get_chunks(doc_a.doc_id))
    sections_b = group_by_section(deps.get_chunks(doc_b.doc_id))
    pairs, only_a, only_b = match_sections(sections_a, sections_b)

    warnings = []
    if doc_a.family_id != doc_b.family_id:
        warnings.append("These documents are not versions of the same policy, so they are compared section by section.")

    differences = []
    for sa in only_a:
        chunk = sa.chunks[0]
        differences.append(Difference(
            section=section_name(sa), change="removed",
            summary=f"Section \"{section_name(sa)}\" is in {doc_a.title} ({describe_version(doc_a)}) "
                    f"but not in {doc_b.title} ({describe_version(doc_b)}).",
            citation_a=make_citation(chunk, doc_a, first_line(chunk.text)),
        ))
    for sb in only_b:
        chunk = sb.chunks[0]
        differences.append(Difference(
            section=section_name(sb), change="added",
            summary=f"Section \"{section_name(sb)}\" is in {doc_b.title} ({describe_version(doc_b)}) "
                    f"but not in {doc_a.title} ({describe_version(doc_a)}).",
            citation_b=make_citation(chunk, doc_b, first_line(chunk.text)),
        ))
    for sa, sb in pairs:
        if normalise(sa.text) == normalise(sb.text):
            continue  # same words, maybe different line breaks: not a change
        removed, added = changed_lines(sa.text, sb.text)
        differences.append(summarise_change(sa, sb, doc_a, doc_b, removed, added))

    return ComparisonResult(doc_a=doc_a, doc_b=doc_b, differences=differences, warnings=warnings)


# ---------- mode 2: two different documents on a topic ----------

def find_passage(passages: list[Passage], chunk_id: str, quote: str) -> Passage | None:
    for p in passages:
        if p.chunk.chunk_id == chunk_id and quote_in_text(quote, p.chunk.text):
            return p
    return None


def compare_on_topic(doc_a: DocumentRecord, doc_b: DocumentRecord, topic: str, user: User) -> ComparisonResult:
    def relevant(doc):
        found = deps.search(topic, user, k=4, include_superseded=True, doc_ids=[doc.doc_id])
        return [p for p in found if p.score >= config.ABSTAIN_SCORE]

    passages_a, passages_b = relevant(doc_a), relevant(doc_b)
    result = ComparisonResult(doc_a=doc_a, doc_b=doc_b, differences=[])

    for doc, found in ((doc_a, passages_a), (doc_b, passages_b)):
        if not found:
            result.warnings.append(f'{doc.title} says nothing about "{topic}".')
    if not passages_a or not passages_b:
        return result  # nothing to compare on one side: do not invent a difference

    unverified = f'The comparison on "{topic}" could not be verified against the documents, so no difference is reported.'
    try:
        reply, _ = llm.call_structured(generate.TopicComparison,
                                       generate.topic_messages(topic, passages_a, passages_b))
    except Exception:
        result.warnings.append(unverified)
        return result

    if not reply.a_has_topic or not reply.b_has_topic:
        for doc, has in ((doc_a, reply.a_has_topic), (doc_b, reply.b_has_topic)):
            if not has:
                result.warnings.append(f'{doc.title} says nothing about "{topic}".')
        return result

    p_a = find_passage(passages_a, reply.chunk_id_a, reply.quote_a)
    p_b = find_passage(passages_b, reply.chunk_id_b, reply.quote_b)
    if p_a is None or p_b is None or not numbers_supported(reply.summary, reply.quote_a + " " + reply.quote_b):
        result.warnings.append(unverified)
        return result

    if not reply.differs:
        result.warnings.append(f'No difference found between the two documents on "{topic}".')
        return result

    result.differences.append(Difference(
        section=topic, change="changed", summary=reply.summary.strip(),
        citation_a=make_citation(p_a.chunk, p_a.doc, reply.quote_a),
        citation_b=make_citation(p_b.chunk, p_b.doc, reply.quote_b),
    ))
    return result
