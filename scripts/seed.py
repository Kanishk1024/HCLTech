"""Validate the full dataset, then rebuild only this project's generated storage.

Run: python scripts/seed.py
Missing/corrupt input never triggers deletion of existing storage.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.prepare_dataset import CORPUS, EXTRA, expense_v2_text
from data.user_fixtures import load_users
from policyqa import config
from policyqa.ingest.api import ingest_file, get_chunks, get_document
from policyqa.ingest.loaders import load_file
from policyqa.ingest.metadata import extract_metadata


def _is_linked(path: Path) -> bool:
    """Python 3.11-compatible rejection of symlinks AND Windows junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse_point)


def preflight(data_dir: Path) -> list[dict]:
    manifest = data_dir / "manifest.csv"
    with manifest.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != ["filename", "department", "visibility"]:
            raise ValueError("Unexpected manifest columns")
        rows = list(reader)
    expected = {"policies/" + n: (d, "everyone") for n, d in CORPUS}
    expected.update({"extra/" + n: (d, v) for n, d, v in EXTRA})
    if len(rows) != 16 or {r["filename"] for r in rows} != set(expected):
        raise ValueError("The manifest must list all 11 originals and exactly five specified extras")
    # Validate existence and scope for ALL paths before loading the first document.
    resolved = data_dir.resolve()
    for row in rows:
        file = (data_dir / row["filename"]).resolve()
        if not file.is_relative_to(resolved):
            raise ValueError("Manifest path escapes data directory")
        if (row["department"], row["visibility"]) != expected[row["filename"]]:
            raise ValueError("Manifest department or visibility differs from the agreed dataset")
        if not file.is_file():
            raise FileNotFoundError(f"Dataset incomplete: {row['filename']}")
    hashes = [hashlib.sha256((data_dir / row["filename"]).read_bytes()).hexdigest() for row in rows]
    if len(set(hashes)) != 16:
        raise ValueError("Dataset must contain 16 distinct source files, not renamed duplicates")
    loaded = {}
    for row in rows:
        file = data_dir / row["filename"]
        if file.suffix.lower() == ".pdf" and not file.read_bytes().startswith(b"%PDF-"):
            raise ValueError(f"Invalid PDF signature: {file.name}")
        pages = load_file(str(file))
        loaded[row["filename"]] = "".join(p.text + ("" if p.text.endswith("\n") else "\n") for p in pages)
    original = loaded["policies/expense-reimbursement-policy.pdf"]
    wanted_v2, _ = expense_v2_text(original)
    actual_v2 = loaded["extra/expense-reimbursement-policy-v2.docx"]
    # The minimal DOCX writer may add a trailing empty paragraph; no body words may differ.
    if actual_v2.rstrip("\n") != wanted_v2.rstrip("\n"):
        raise ValueError("Expense v2 differs from the required two body edits and stated header edits")
    unknown = extract_metadata(loaded["extra/team-offsite-guidelines.txt"], "team-offsite-guidelines.txt")
    if any(unknown[k] for k in ("policy_id", "version_label", "effective_date", "last_revised")):
        raise ValueError("Unknown-status fixture must not state identity/version/date metadata")
    if "60 calendar days" not in loaded["extra/travel-and-expense-quick-guide.docx"]:
        raise ValueError("Conflict fixture is missing its explicitly planted deadline")
    for name, expected_text in (
        ("finance-budget-approval-sop.docx", "budget worksheet"),
        ("legal-contract-review-sop.docx", "governing-law clause"),
    ):
        if expected_text not in loaded["extra/" + name]:
            raise ValueError("Restricted fixture does not contain the documented evaluation fact")
    return rows


def rebuild(data_dir: Path, storage_dir: Path) -> dict:
    rows = preflight(data_dir)
    users = load_users(data_dir / "users.csv")
    admin = next(u for u in users if u.role == "admin" and u.account_status == "active")
    # Keep tests sandboxed and reject arbitrary target paths before recursive deletion.
    if _is_linked(storage_dir):
        raise ValueError("Seed reset target must not be a linked directory")
    storage = storage_dir.resolve()
    approved_storage = config.STORAGE_DIR.resolve()
    if storage != approved_storage or storage.name != "storage":
        raise ValueError("Seed reset target must be the configured project storage directory")
    if storage == ROOT or not storage.is_relative_to(ROOT):
        raise ValueError("Seed reset target escapes this project")
    if config.REGISTRY_DB.resolve().parent != storage:
        raise ValueError("Registry database must be inside the reset storage directory")
    if storage.exists():
        # Refuse symlinks/junctions anywhere underneath the reset target.
        if any(_is_linked(p) for p in storage.rglob("*")):
            raise ValueError("Storage contains linked paths; refusing recursive deletion")
        shutil.rmtree(storage)
    storage.mkdir(parents=True)
    # Originals always precede extras regardless of manifest row order.
    rows.sort(key=lambda r: (not r["filename"].startswith("policies/"), r["filename"]))
    results = [ingest_file(str(data_dir / r["filename"]), r["department"], r["visibility"], admin) for r in rows]
    expense = [get_document(r.doc_id) for r in results if r.family_id == "ACME-FIN-001"]
    if sorted(r.status for r in expense) != ["current", "superseded"]:
        raise RuntimeError("Expense version chain failed post-seed validation")
    if len({r.doc_id for r in results}) != 16 or not all(get_chunks(r.doc_id) for r in results):
        raise RuntimeError("Seed did not create 16 distinct documents with chunks")
    report = {"seeded_documents": len(results), "registry": str(config.REGISTRY_DB),
              "document_ids": sorted(r.doc_id for r in results),
              "integration": "Check warnings: absent retrieval/audit means standalone mode, not full application readiness"}
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="Validate all dataset inputs without resetting storage")
    args = parser.parse_args()
    try:
        if args.check_only:
            preflight(ROOT / "data")
            print("Dataset preflight passed: all 16 documents verified")
        else:
            print(json.dumps(rebuild(ROOT / "data", config.STORAGE_DIR), indent=2))
    except (FileNotFoundError, ValueError, ImportError, RuntimeError) as exc:
        print(f"Seed incomplete: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
