"""Fetch document data only and generate deterministic, explicitly synthetic fixtures.

Run from the repository root: python -m data.prepare_dataset --download
No external repository code is executed. No model is imported or downloaded.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request
import zipfile
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
DATA = ROOT / "data"
SOURCE_BASE = "https://raw.githubusercontent.com/chindris-mihai-alexandru/policy-rag-app/main/docs/"
CORPUS = [
    ("acceptable-use-policy.pdf", "IT"),
    ("benefits-overview.pdf", "HR"),
    ("code-of-conduct.pdf", "Legal"),
    ("expense-reimbursement-policy.pdf", "Finance"),
    ("holiday-schedule.pdf", "Operations"),
    ("information-security-policy.pdf", "IT"),
    ("onboarding-guide.pdf", "HR"),
    ("performance-review-policy.pdf", "Operations"),
    ("pto-and-leave-policy.pdf", "HR"),
    ("public_counsel_employee_handbook.pdf", "HR"),
    ("remote-work-policy.pdf", "Operations"),
]
EXTRA = [
    ("expense-reimbursement-policy-v2.docx", "Finance", "everyone"),
    ("travel-and-expense-quick-guide.docx", "General", "everyone"),
    ("team-offsite-guidelines.txt", "General", "everyone"),
    ("finance-budget-approval-sop.docx", "Finance", "department_only"),
    ("legal-contract-review-sop.docx", "Legal", "department_only"),
]


def write_docx(path: Path, text: str, compact: bool = False) -> None:
    """Minimal standard OOXML; fixed ZIP timestamps make repeated generation stable."""
    paragraphs = []
    for line in text.split("\n"):
        if re.match(r"^\d+(?:\.\d+)*\.?\s+\S", line):
            style = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        else:
            style = ""
        paragraphs.append(f'<w:p>{style}<w:r><w:t xml:space="preserve">{escape(line)}</w:t></w:r></w:p>')
    entries = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + "".join(paragraphs) + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="900" w:bottom="900" w:left="900" w:right="900"/></w:sectPr></w:body></w:document>',
        "word/_rels/document.xml.rels": '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "word/styles.xml": '<?xml version="1.0" encoding="UTF-8"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:rPr><w:sz w:val="20"/></w:rPr></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="Heading 1"/><w:basedOn w:val="Normal"/><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style></w:styles>',
    }
    if compact:
        # The original expense PDF is six pages, not the catalogue's approximate
        # three. Preserve ALL its text in a compact two-column reference layout.
        entries["word/document.xml"] = entries["word/document.xml"].replace(
            '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="900" w:bottom="900" w:left="900" w:right="900"/></w:sectPr>',
            '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/><w:pgMar w:top="600" w:bottom="600" w:left="600" w:right="600"/><w:cols w:num="2" w:space="360"/></w:sectPr>',
        )
        entries["word/styles.xml"] = entries["word/styles.xml"].replace(
            '<w:rPr><w:sz w:val="20"/></w:rPr>',
            '<w:pPr><w:spacing w:before="0" w:after="0" w:line="210" w:lineRule="exact"/></w:pPr><w:rPr><w:sz w:val="18"/></w:rPr>',
        ).replace('<w:rPr><w:b/><w:sz w:val="24"/></w:rPr>',
                  '<w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="exact"/></w:pPr><w:rPr><w:b/><w:sz w:val="20"/></w:rPr>')
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, value.encode("utf-8"))


def write_independent_fixtures(data_dir: Path) -> None:
    extra = data_dir / "extra"
    extra.mkdir(parents=True, exist_ok=True)
    write_docx(extra / "travel-and-expense-quick-guide.docx", """Acme Corp - Travel and Expense Quick Guide
Policy ID: ACME-GEN-TRAVEL-GUIDE
Effective Date: July 1, 2026
Last Revised: July 1, 2026
Approved By: Synthetic Operations Policy Owner
1. Purpose
This synthetic guide provides a summary of business expense submission procedures.
2. Submission Deadline
Employees must submit reimbursement requests within 60 calendar days of the expense.
3. Policy Owner
Ask the Finance policy owner to resolve any disagreement between this guide and the Expense Reimbursement Policy.""")
    (extra / "team-offsite-guidelines.txt").write_text("""Team Offsite Guidelines
1. Purpose
These synthetic guidelines describe how teams arrange an offsite meeting.
2. Planning
Discuss the proposed location and agenda with your manager before booking.
3. Expenses
Consult the applicable expense policy. These guidelines do not establish a budget or reimbursement deadline.
""", encoding="utf-8")
    write_docx(extra / "finance-budget-approval-sop.docx", """Acme Corp - Finance Budget Approval SOP
Policy ID: ACME-FIN-BUDGET-SOP
Effective Date: July 1, 2026
Approved By: Synthetic Finance Policy Owner
1. Purpose
This synthetic internal procedure describes Finance budget review.
2. Review Procedure
Finance reviewers must attach the budget worksheet and record the cost centre before review.
3. Approval Routing
The Finance department head reviews completed budget requests. This document does not grant automatic approval.
4. Evidence Retention
Record the request identifier and reviewer decision in the approved Finance register.""")
    write_docx(extra / "legal-contract-review-sop.docx", """Acme Corp - Legal Contract Review SOP
Policy ID: ACME-LEG-CONTRACT-SOP
Effective Date: July 1, 2026
Approved By: Synthetic Legal Policy Owner
1. Purpose
This synthetic internal procedure describes Legal contract review.
2. Review Procedure
Legal reviewers must verify the counterparty name and the proposed governing-law clause.
3. Escalation
Escalate nonstandard liability clauses to the Legal department head before signature.
4. Approval Boundary
Completion of review does not itself authorize signature or constitute binding legal approval.""")


def expense_v2_text(original: str) -> tuple[str, list[dict]]:
    """Fail on ambiguous source text rather than manufacture an alleged full copy."""
    from policyqa.ingest.metadata import extract_metadata

    meta = extract_metadata(original, "expense-reimbursement-policy.pdf")
    if meta["family_id"] != "ACME-FIN-001" or meta["effective_date"] != "2026-01-01":
        raise ValueError("Original expense policy identity/date differs from the task; review source")
    edits = []
    changed = original
    for pattern, replacement, fact, context in [
        (r"\b30 (?:calendar )?days\b", None, "submission deadline", r"\b(?:submit(?:ted)?|submission|reimbursement requests)\b"),
        (r"\$500\b", "$750", "pre-approval threshold", r"\bpre[- ]approval\b"),
    ]:
        matches = []
        for match in re.finditer(pattern, changed):
            start = changed.rfind("\n", 0, match.start()) + 1
            end = changed.find("\n", match.end())
            line = changed[start:end if end >= 0 else len(changed)]
            if re.search(context, line, re.I):
                matches.append(match)
        if len(matches) != 1:
            raise ValueError(f"Expected exactly one unambiguous {fact} span; found {len(matches)}")
        match = matches[0]
        old = match.group()
        new = replacement or old.replace("30", "45", 1)
        section = next((m.group() for m in reversed(list(re.finditer(
            r"^\d+(?:\.\d+)*\.?\s+\S[^\r\n]*", changed[:match.start()], re.M)))), "")
        edits.append({"fact": fact, "old": old, "new": new, "section": section})
        changed = changed[:match.start()] + new + changed[match.end():]
    # Header changes are explicit synthetic metadata, separate from the two body facts.
    changed, count = re.subn(r"^Effective Date:[^\r\n]*", "Effective Date: July 1, 2026", changed, count=1, flags=re.M)
    if count != 1:
        raise ValueError("Cannot find the source effective-date header")
    changed = re.sub(r"^Last Revised:[^\r\n]*", "Last Revised: July 1, 2026", changed, count=1, flags=re.M)
    if re.search(r"^Version:", changed, re.M):
        raise ValueError("Original unexpectedly states a version; do not overwrite it")
    changed = changed.replace("Policy ID: ACME-FIN-001", "Policy ID: ACME-FIN-001\nVersion: 2", 1)
    return changed, edits


def write_manifest(data_dir: Path) -> None:
    with (data_dir / "manifest.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["filename", "department", "visibility"])
        writer.writerows(("policies/" + name, dept, "everyone") for name, dept in CORPUS)
        writer.writerows(("extra/" + name, dept, visibility) for name, dept, visibility in EXTRA)


def prepare(download: bool = False, data_dir: Path = DATA) -> dict:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "policies").mkdir(exist_ok=True)
    write_manifest(data_dir)
    write_independent_fixtures(data_dir)
    errors = []
    if download:
        for name, _ in CORPUS:
            target = data_dir / "policies" / name
            if target.exists():
                continue
            try:
                with urllib.request.urlopen(SOURCE_BASE + name, timeout=20) as response:
                    content = response.read(30_000_001)
                if len(content) > 30_000_000 or not content.startswith(b"%PDF-"):
                    raise ValueError("Not a PDF or exceeds the 30 MB source-file limit")
                target.write_bytes(content)
            except (OSError, ValueError, urllib.error.URLError) as exc:
                errors.append(f"{name}: {type(exc).__name__}")
    source = data_dir / "policies" / "expense-reimbursement-policy.pdf"
    edits = []
    if source.exists():
        try:
            from policyqa.ingest.loaders import load_file
            original = "".join(p.text + ("" if p.text.endswith("\n") else "\n") for p in load_file(str(source)))
            changed, edits = expense_v2_text(original)
            write_docx(data_dir / "extra" / "expense-reimbursement-policy-v2.docx", changed, compact=True)
        except (ImportError, ValueError, RuntimeError) as exc:
            errors.append(f"Expense v2 not verified: {type(exc).__name__}: {exc}")
    files, missing = [], []
    for subdir, rows in (("policies", CORPUS), ("extra", EXTRA)):
        for row in rows:
            name = row[0]
            path = data_dir / subdir / name
            if not path.is_file():
                missing.append(f"{subdir}/{name}")
            else:
                origin = SOURCE_BASE + name if subdir == "policies" else "original synthetic fixture"
                if name == "expense-reimbursement-policy-v2.docx":
                    origin = "synthetic adaptation of policies/expense-reimbursement-policy.pdf"
                files.append({"filename": f"{subdir}/{name}", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                              "origin": origin})
    status = {"complete": False, "expected_documents": 16, "present_documents": len(files),
              "missing": missing, "errors": errors, "expense_v2_changes": edits, "files": files,
              "note": "Presence alone is not completion. Run seed preflight and pytest after all files are available."}
    if not missing and not errors:
        try:
            from scripts.seed import preflight
            preflight(data_dir)
            status["complete"] = True
            status["note"] = "All 16 documents passed dataset preflight. Module tests and teammate integration remain separate checks."
        except (ImportError, ValueError, OSError, RuntimeError) as exc:
            status["errors"].append(f"Dataset validation: {type(exc).__name__}: {exc}")
    (data_dir / "dataset_status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Download PDFs as data only")
    args = parser.parse_args()
    status = prepare(download=args.download)
    print(f"Dataset: {status['present_documents']}/16 files present; complete={status['complete']}")
    for message in status["errors"]:
        print(message)
    if status["missing"]:
        print("Missing: " + ", ".join(status["missing"]))
    return 1 if status["missing"] or status["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
