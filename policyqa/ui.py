"""Small display helpers for app.py, kept here so they can be tested without running Streamlit."""
import html

from policyqa import backend
from policyqa.permissions import can_read
from policyqa.schemas import Citation, User


def citation_title(c: Citation) -> str:
    version = c.version_label or "version not stated"
    section = c.section or "no section heading"
    page = f"page {c.page}" if c.page else "no page number"
    return f"{c.title}, {version}, {section}, {page}"


def plain(text: str) -> str:
    """Stop Streamlit reading the text between two dollar amounts as a maths formula."""
    return text.replace("$", "\\$")


def highlight(passage: str, quote: str) -> str:
    """HTML for a passage with the quote marked. Everything is escaped first: document text is untrusted."""
    safe, safe_quote = html.escape(passage), html.escape(quote)
    if quote and safe_quote in safe:
        safe = safe.replace(safe_quote, f"<mark>{safe_quote}</mark>", 1)
    return safe.replace("$", "&#36;").replace("\n", "<br>")


def passage_text_for(user: User, doc_id: str, chunk_id: str) -> str | None:
    """The passage text, or None if it no longer exists or this user may not read the document."""
    try:
        doc = backend.get_document(doc_id)
    except KeyError:
        return None
    if doc is None or not can_read(user, doc):
        return None
    return next((c.text for c in backend.get_chunks(doc_id) if c.chunk_id == chunk_id), None)
