"""Format-aware extraction. Chunking must preserve the strings produced here."""
from dataclasses import dataclass, field
from pathlib import Path
import re
import zipfile


@dataclass
class LoadedPage:
    page: int
    text: str
    # Heading offsets are positions in text, not rewritten prefixes.
    headings: list[tuple[int, str]] = field(default_factory=list)


def _pdf_page_text(page, fallback: str) -> str:
    """Replace table regions once, retaining text outside their bounding boxes."""
    tables = page.find_tables().tables
    if not tables:
        return fallback
    regions = [table.bbox for table in tables]
    pieces = []
    for table in tables:
        rows = table.extract()
        # Newlines in individual cells become spaces; clipped cells remain clipped.
        text = "\n".join(
            " | ".join((cell or "").replace("\n", " ") for cell in row)
            for row in rows
        )
        pieces.append((table.bbox[1], table.bbox[0], text + "\n"))
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            x0, y0, x1, y1 = line["bbox"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            if any(a <= cx <= c and b <= cy <= d for a, b, c, d in regions):
                continue
            pieces.append((y0, x0, "".join(s["text"] for s in line["spans"]) + "\n"))
    return "".join(text for _, _, text in sorted(pieces, key=lambda p: (p[0], p[1])))


def load_file(path: str) -> list[LoadedPage]:
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(source)
    suffix = source.suffix.lower()
    if suffix == ".txt":
        pages = [LoadedPage(0, source.read_text(encoding="utf-8"))]
    elif suffix == ".pdf":
        with source.open("rb") as stream:
            if not stream.read(5).startswith(b"%PDF-"):
                raise ValueError("Invalid PDF file signature")
        import pymupdf
        from langchain_community.document_loaders import PyMuPDFLoader

        documents = PyMuPDFLoader(str(source), mode="page").load()
        with pymupdf.open(source) as pdf:
            if len(documents) != len(pdf):
                raise ValueError("PDF loader returned an unexpected page count")
            pages = [
                LoadedPage(i + 1, _pdf_page_text(page, documents[i].page_content))
                for i, page in enumerate(pdf)
            ]
    elif suffix == ".docx":
        if not zipfile.is_zipfile(source):
            raise ValueError("Invalid DOCX package")
        with zipfile.ZipFile(source) as archive:
            if sum(info.file_size for info in archive.infolist()) > 100_000_000:
                raise ValueError("DOCX expanded content exceeds the supported size")
        from docx import Document

        doc = Document(source)
        parts, headings, offset = [], [], 0
        # iter_inner_content preserves interleaving of paragraphs and tables.
        for item in doc.iter_inner_content():
            if hasattr(item, "rows"):
                text = "\n".join(" | ".join(c.text for c in row.cells) for row in item.rows)
            else:
                text = item.text
                if re.match(r"^(Heading\s*\d+|Title)$", item.style.name, re.I):
                    headings.append((offset, text))
            parts.append(text + "\n")
            offset += len(text) + 1
        pages = [LoadedPage(0, "".join(parts), headings)]
    else:
        raise ValueError(f"Unsupported file type {suffix!r}; use PDF, DOCX or TXT")
    if not any(p.text.strip() for p in pages):
        raise ValueError("No extractable text; supply a text PDF or perform approved OCR first")
    return pages
