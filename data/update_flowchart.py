"""Refresh a standalone block-only overview from real dataset/user status."""
import csv
import html
import json
from pathlib import Path
import subprocess
import re

DATA = Path(__file__).resolve().parent


def main() -> None:
    status = json.loads((DATA / "dataset_status.json").read_text(encoding="utf-8"))
    with (DATA / "users.csv").open(encoding="utf-8", newline="") as stream:
        users = list(csv.DictReader(stream))
    departments = ["General", "HR", "Finance", "Legal", "IT", "Operations"]
    env_text = "Required: Python 3.11 .venv"
    env_config = DATA.parent / ".venv/pyvenv.cfg"
    if env_config.exists():
        match = re.search(r"^version = (.+)$", env_config.read_text(encoding="utf-8"), re.M)
        if match:
            env_text = "Repository .venv: Python " + match.group(1).strip()
    proof_path = DATA / "docs/verification.json"
    proof = json.loads(proof_path.read_text(encoding="utf-8")) if proof_path.exists() else {}
    verification = "Pinned-environment verification pending"
    if proof.get("module_acceptance_complete"):
        verification = f"{proof['tests_passed']} tests passed · no skips · pins verified"
    branch = "p1-ingest branch awaits the existing repo clone"
    if (DATA.parent / ".git").exists():
        result = subprocess.run(["git", "-C", str(DATA.parent), "branch", "--show-current"],
                                capture_output=True, text=True)
        branch = "Git branch: " + (result.stdout.strip() if result.returncode == 0 else "unverified")
    elif (DATA.parent / "HCLTech" / ".git").exists():
        branch = "Clone available in HCLTech; review and transfer pending"
    rows = [
        [f"Source PDFs: {11 - sum(x.startswith('policies/') for x in status['missing'])}/11",
         f"Synthetic fixtures: {5 - sum(x.startswith('extra/') for x in status['missing'])}/5",
         f"Manifest: {status['expected_documents']} documents",
         "Dataset " + ("VERIFIED" if status["complete"] else "INCOMPLETE")],
        ["Login user", "Account active / flagged / disabled", "Flagged or disabled → DENY", "Role + home department + read grants"],
        ["PDF / DOCX / TXT upload", "Upload permission + file type + size", "SHA-256 + duplicate check", "Private source snapshot"],
        ["PDF pages + table rows / DOCX paragraphs / TXT", "Title + policy ID + version + dates", "Uploader confirmation / validated overrides", "Section chunks + exact text + source page"],
        ["Policy family + owner + visibility", "New → current / unknown", "Replacement → pending / authorized approval", "SQLite documents + chunks"],
        ["Pending version", "Head / admin approval", "Index before publication", "Current + unknown predecessors → superseded"],
        ["Active user", "everyone / department / explicit read grant", "current + unknown (+ requested historical)", "searchable_doc_ids → retrieval teammate"],
        ["Chunk IDs → index_chunks", "Event IDs → log_event", "Registry helpers → app teammate", "Tests + seed preflight → handoff"],
        ["Document: hash + family + title + department + visibility", "Version: label + effective date + revised date + status", "Provenance: source + upload user/time + approval user/time", "Chunk: ID + document ID + section + page + raw text"],
        [env_text, verification, branch, "No local model weights"],
    ]
    with (DATA / "manifest.csv").open(encoding="utf-8", newline="") as stream:
        for item in csv.DictReader(stream):
            rows.append([item["filename"], "Owner: " + item["department"],
                         "Visibility: " + item["visibility"],
                         "FILE MISSING" if item["filename"] in status["missing"] else "FILE PRESENT"])
    for user in users:
        grants = ", ".join(d for d in departments if user[d] == "1")
        rows.append([f"{user['user_id']} · {user['name']}",
                     f"{user['role']} · home: {user['primary_department']}",
                     f"Read grants: {grants}", f"Account: {user['account_status']}"])
    rendered = "".join('<div class="lane">' + "".join(
        '<div class="block">' + html.escape(block) + '</div>' for block in row
    ) + '</div>' for row in rows)
    page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Person 1 · Intake flow</title><style>
    *{box-sizing:border-box}body{margin:0;padding:25px;background:#eef3f8;color:#17314e;font:15px/1.5 system-ui,sans-serif}.lane{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:26px;margin:0 auto 24px;max-width:1280px}.block{border:2px solid #4179b4;border-radius:10px;background:white;padding:18px;position:relative;overflow-wrap:anywhere;display:flex;align-items:center;justify-content:center;text-align:center;min-height:90px}.block:not(:last-child):after{content:'→';position:absolute;right:-23px;font-size:21px;color:#4179b4}.lane:first-child .block{background:#fff5dc;border-color:#a47a22}.lane:nth-child(2) .block{background:#e5f6ee;border-color:#247b5e}@media(max-width:700px){.lane{grid-template-columns:1fr;gap:26px}.block:not(:last-child):after{content:'↓';right:50%;bottom:-28px}}@media print{body{background:white;padding:10px}.lane{break-inside:avoid}.block{padding:9px;font-size:11px;min-height:65px}}
    </style><body>''' + rendered + '</body></html>'
    (DATA / "docs" / "intake-flow.html").write_text(page, encoding="utf-8")
    print("Updated data/docs/intake-flow.html")


if __name__ == "__main__":
    main()
