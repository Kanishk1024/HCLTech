"""Section-aware, source-preserving chunks with 1-based PDF start pages."""
import re

from policyqa.ingest.loaders import LoadedPage
from policyqa.schemas import Chunk

SECTION = re.compile(r"^\d+(?:\.\d+)*\.?\s+\S[^\r\n]*", re.M)


def chunk_pages(pages: list[LoadedPage], doc_id: str) -> list[Chunk]:
    text, page_starts, headings = "", [], []
    for page in pages:
        start = len(text)
        page_starts.append((start, page.page))
        headings.extend((start + offset, title) for offset, title in page.headings if title)
        text += page.text
        # A page boundary has one explicit separator; no page text is cleaned.
        if not page.text.endswith("\n"):
            text += "\n"
    headings.extend((m.start(), m.group()) for m in SECTION.finditer(text))
    # Title styles are useful for metadata, but a document title is not a clause.
    headings = sorted(set(headings))
    if headings and headings[0][0] > 0:
        headings.insert(0, (0, ""))
    if not headings:
        headings = [(0, "")]
    chunks = []
    for number, (start, section) in enumerate(headings):
        end = headings[number + 1][0] if number + 1 < len(headings) else len(text)
        segment = text[start:end]
        if not segment.strip():
            continue
        if len(segment) <= 2400:
            pieces = [(0, segment)]
        else:
            from langchain_text_splitters import RecursiveCharacterTextSplitter

            splitter = RecursiveCharacterTextSplitter(
                chunk_size=2400, chunk_overlap=200, add_start_index=True,
                strip_whitespace=False, keep_separator=True,
            )
            docs = splitter.create_documents([segment])
            pieces = [(d.metadata["start_index"], d.page_content) for d in docs]
        for relative, piece in pieces:
            if relative < 0 or segment[relative:relative + len(piece)] != piece:
                raise ValueError("Splitter output is not an exact source substring")
            absolute = start + relative
            # If a piece starts with whitespace across pages, locate its first character.
            absolute += len(piece) - len(piece.lstrip())
            page = next(p for offset, p in reversed(page_starts) if offset <= absolute)
            chunks.append(Chunk(chunk_id=f"{doc_id}#{len(chunks):03d}", doc_id=doc_id,
                                section=section, page=page, text=piece))
    return chunks
