"""Deterministic metadata extraction; missing or incomplete dates stay unknown."""
from pathlib import Path
import re
import unicodedata

from dateutil.parser import parse, ParserError

VERSION = re.compile(r"\b(?:version\s*|v\s*)(\d+(?:\.\d+)*)\b", re.I)
FIELDS = {
    "policy_id": "Policy ID", "effective_date": "Effective Date",
    "last_revised": "Last Revised", "approved_by_in_doc": "Approved By",
}
METADATA_KEYS = {"title", "policy_id", "family_id", "version_label", "effective_date",
                 "last_revised", "approved_by_in_doc"}


def parse_date(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    # dateutil supplies missing date components; reject those inputs instead.
    iso = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value))
    named = bool(re.fullmatch(r"[A-Za-z]+\s+\d{1,2},?\s+\d{4}", value))
    if not (iso or named):
        return ""
    try:
        return parse(value, fuzzy=False).date().isoformat()
    except (ParserError, ValueError, OverflowError):
        return ""


def title_family(title: str) -> str:
    title = VERSION.sub("", title)
    title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def extract_metadata(first_page: str, path: str) -> dict:
    result = {}
    lines = [line.strip() for line in first_page.splitlines() if line.strip()]
    title = Path(path).stem
    for line in lines:
        candidate = re.sub(r"^Acme Corp\s*[-–—]\s*", "", line, flags=re.I).strip()
        # The real PDFs put this running banner above the specific policy title.
        # Ignore it for METADATA only; extracted/chunk text remains untouched.
        if candidate.casefold() == "official policy document" or re.fullmatch(r"Page\s+\d+", candidate, re.I):
            continue
        if re.match(r"^(Policy ID|Version|Effective Date|Last Revised|Approved By)\s*:", candidate, re.I):
            continue
        title = candidate
        break
    result["title"] = title
    for key, label in FIELDS.items():
        found = re.search(rf"^{label}\s*:\s*([^\r\n]*)", first_page, re.M | re.I)
        value = found.group(1).strip() if found else ""
        result[key] = parse_date(value) if key in ("effective_date", "last_revised") else value
    stated = re.search(r"^Version\s*:\s*([^\r\n]*)", first_page, re.M | re.I)
    match = VERSION.search(result["title"]) or VERSION.search(Path(path).stem.replace("_", " "))
    result["version_label"] = stated.group(1).strip() if stated else (match.group(1) if match else "")
    result["family_id"] = result["policy_id"] or title_family(result["title"])
    if not result["family_id"]:
        result["family_id"] = title_family(Path(path).stem)
    return result


def apply_overrides(metadata: dict, overrides: dict | None) -> dict:
    result = dict(metadata)
    overrides = overrides or {}
    unexpected = set(overrides) - METADATA_KEYS
    if unexpected:
        raise ValueError("Unsupported metadata override fields: " + ", ".join(sorted(unexpected)))
    if any(not isinstance(v, str) for v in overrides.values()):
        raise ValueError("Metadata overrides must contain strings")
    result.update({k: v.strip() for k, v in overrides.items()})
    for key in ("effective_date", "last_revised"):
        if key in overrides and result[key]:
            parsed = parse_date(result[key])
            if not parsed:
                raise ValueError(f"{key} must be a complete date")
            result[key] = parsed
    if not result["title"]:
        raise ValueError("Document title must not be empty")
    derived = result["policy_id"] or title_family(result["title"])
    if "family_id" in overrides and overrides["family_id"] != derived:
        raise ValueError("family_id must match the stated policy ID or normalized title")
    result["family_id"] = derived
    if not derived:
        raise ValueError("Document family must not be empty")
    return result
