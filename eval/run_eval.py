"""Run every question in eval/questions.json as its `ask_as` user and write results.json + report.md.

    python eval/run_eval.py
    python eval/run_eval.py --questions other.json --out some_folder

Exit code 2 means a leak was detected.
"""
import argparse
import json
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from policyqa import backend, config                 # noqa: E402
from policyqa.permissions import can_read             # noqa: E402
from policyqa.users import get_user                   # noqa: E402

TYPES = ["direct", "cross_document", "unanswerable", "version_trap", "conflict", "ambiguous", "restricted"]
ANSWERS = ("answer", "answer_with_warning")
REQUIRED = ["id", "type", "ask_as", "question", "expected_decision"]
TOP_N = 5


# ====================================================================== loading
def validate_questions(questions: list[dict]) -> list[str]:
    problems, seen = [], set()
    for i, q in enumerate(questions):
        name = q.get("id", f"entry {i}")
        problems += [f"{name}: missing '{k}'" for k in REQUIRED if not q.get(k)]
        if q.get("type") and q["type"] not in TYPES:
            problems.append(f"{name}: unknown type '{q['type']}'")
        if name in seen:
            problems.append(f"{name}: duplicate id")
        seen.add(name)
        if q.get("ask_as"):
            try:
                get_user(q["ask_as"])
            except KeyError:
                problems.append(f"{name}: unknown user '{q['ask_as']}'")
        if q.get("expected_decision") in ANSWERS and not (q.get("expected_family") and q.get("must_include")):
            problems.append(f"{name}: answerable questions need 'expected_family' and 'must_include'")
    return problems


# ====================================================================== running
def run_question(q: dict) -> dict:
    """Ask one question and record everything the metrics need."""
    user = get_user(q["ask_as"])
    row = {**q, "decision": "error", "answer": "", "warnings": [], "passages": [], "citations": [], "error": ""}
    start = time.perf_counter()
    try:
        result = backend.answer_question(q["question"], user)
    except Exception as exc:
        row.update(error=f"{type(exc).__name__}: {exc}", latency_s=round(time.perf_counter() - start, 3))
        return row
    row.update(latency_s=round(time.perf_counter() - start, 3), decision=result.decision,
               answer=result.answer, warnings=result.warnings, model=result.model,
               prompt_version=result.prompt_version)
    docs = {p.doc.doc_id: p.doc for p in result.passages}
    row["passages"] = [{"chunk_id": p.chunk.chunk_id, "doc_id": p.doc.doc_id, "family_id": p.doc.family_id,
                        "section": p.chunk.section, "rank": p.rank, "score": round(p.score, 4),
                        "readable": can_read(user, p.doc)} for p in result.passages]
    for claim in result.claims:
        for c in claim.citations:
            doc = docs.get(c.doc_id) or backend.get_document(c.doc_id)
            row["citations"].append({"chunk_id": c.chunk_id, "doc_id": c.doc_id, "family_id": doc.family_id,
                                     "title": c.title, "version_label": c.version_label, "section": c.section,
                                     "page": c.page, "quote": c.quote, "readable": can_read(user, doc)})
    return row


# ====================================================================== metrics (pure functions over rows)
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _as_list(value) -> list:
    return [] if not value else value if isinstance(value, list) else [value]


def is_correct(row: dict, item: dict) -> bool:
    """Does a passage or citation come from the expected policy (and section, when one is given)?"""
    families = [_norm(f) for f in _as_list(row.get("expected_family"))]
    sections = [_norm(s) for s in _as_list(row.get("expected_section"))]
    if _norm(item["family_id"]) not in families:
        return False
    found = _norm(item["section"])
    return not sections or any(found and (s in found or found in s) for s in sections)


def _answerable(rows):
    return [r for r in rows if r["expected_decision"] in ANSWERS]


def _share(num: int, den: int) -> dict:
    return {"num": num, "den": den, "value": round(num / den, 3) if den else None}


def hit_at_5(row: dict) -> bool:
    """Every expected policy has a correct passage in the top 5."""
    top = [p for p in row["passages"] if p["rank"] <= TOP_N and is_correct(row, p)]
    return {_norm(f) for f in _as_list(row.get("expected_family"))} <= {_norm(p["family_id"]) for p in top}


def has_required_text(row: dict) -> bool:
    answer = _norm(row["answer"])
    return (all(_norm(s) in answer for s in _as_list(row.get("must_include")))
            and not any(_norm(s) in answer for s in _as_list(row.get("must_not_include"))))


def has_leak(row: dict) -> bool:
    return any(not item["readable"] for item in row["passages"] + row["citations"])


def compute_metrics(rows: list[dict]) -> dict:
    answerable = _answerable(rows)
    reciprocal = [1 / min(ranks) if (ranks := [p["rank"] for p in r["passages"] if is_correct(r, p)]) else 0.0
                  for r in answerable]
    citations = [(r, c) for r in answerable for c in r["citations"]]
    abstained = [r for r in rows if r["decision"] == "abstain"]
    should_abstain = [r for r in rows if r["expected_decision"] == "abstain"]
    traps = [r for r in rows if r["type"] == "version_trap"]
    restricted = [r for r in rows if r["type"] == "restricted"]
    latencies = [r["latency_s"] for r in rows]
    return {
        "retrieval_hit_rate_at_5": _share(sum(hit_at_5(r) for r in answerable), len(answerable)),
        "mean_reciprocal_rank": {"den": len(reciprocal),
                                 "value": round(statistics.mean(reciprocal), 3) if reciprocal else None},
        "citation_correctness": _share(sum(is_correct(r, c) for r, c in citations), len(citations)),
        "grounded_answer_accuracy": _share(sum(r["decision"] in ANSWERS and has_required_text(r) for r in answerable),
                                           len(answerable)),
        "abstention_precision": _share(sum(r["expected_decision"] == "abstain" for r in abstained), len(abstained)),
        "abstention_recall": _share(sum(r["decision"] == "abstain" for r in should_abstain), len(should_abstain)),
        "false_abstention_rate": _share(sum(r["decision"] == "abstain" for r in answerable), len(answerable)),
        "version_accuracy": _share(sum(r["decision"] in ANSWERS and has_required_text(r) for r in traps), len(traps)),
        "leak_rate": _share(sum(has_leak(r) for r in restricted), len(restricted)),
        "leaks_in_any_question": sum(has_leak(r) for r in rows),
        "latency_s": {"median": statistics.median(latencies) if latencies else None,
                      "slowest": max(latencies) if latencies else None},
        "errors": sum(r["decision"] == "error" for r in rows),
    }


def find_failures(rows: list[dict], limit: int = 5) -> list[dict]:
    """The worst misses, most serious first, each blamed on a pipeline step (a heuristic: review by hand)."""
    found = []
    for r in rows:
        answerable = r["expected_decision"] in ANSWERS
        if has_leak(r):
            issue = (0, "access filter", "returned content the user may not read")
        elif r["decision"] == "error":
            issue = (1, "pipeline error", r["error"])
        elif r["expected_decision"] == "abstain" and r["decision"] in ANSWERS:
            issue = (2, "evidence check / generation", "answered a question that should have been declined")
        elif r["type"] == "version_trap" and not has_required_text(r):
            issue = (3, "version handling", "did not give the current value")
        elif answerable and not hit_at_5(r):
            issue = (4, "search", "the expected passage was not in the top 5")
        elif answerable and r["decision"] not in ANSWERS:
            issue = (5, "evidence check / generation", f"declined an answerable question ({r['decision']})")
        elif answerable and not has_required_text(r):
            issue = (6, "generation", "the answer lacks a required fact")
        elif answerable and not any(is_correct(r, c) for c in r["citations"]):
            issue = (7, "citation check", "no citation points at the expected source")
        elif r["decision"] != r["expected_decision"]:
            issue = (8, "decision logic", f"expected {r['expected_decision']}, got {r['decision']}")
        else:
            continue
        found.append({"priority": issue[0], "id": r["id"], "question": r["question"],
                      "step": issue[1], "what": issue[2]})
    return sorted(found, key=lambda f: f["priority"])[:limit]


# ====================================================================== report
def _fmt(m: dict) -> str:
    if m.get("value") is None:
        return "n/a (no such questions)"
    return f"{m['value']:.1%} ({m['num']}/{m['den']})" if "num" in m else f"{m['value']} (n={m['den']})"


def _note(notes_dir: Path, name: str, owner: str) -> str:
    path = notes_dir / name
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return f"**NOT WRITTEN YET** ({owner} to add `eval/notes/{name}`)."


def _example(row: dict) -> str:
    lines = [f"**Question** (asked as `{row['ask_as']}`): {row['question']}", "",
             f"**Decision:** {row['decision']}", "", f"**Answer:** {row['answer']}", ""]
    lines += [f"- Warning: {w}" for w in row["warnings"]]
    for c in row["citations"]:
        lines.append(f"- Source: {c['title']}, {c['version_label'] or 'version not stated'}, "
                     f"{c['section'] or 'no section'}, page {c['page']}: \"{c['quote']}\"")
    if not row["citations"]:
        lines.append("- No citations.")
    return "\n".join(lines)


def build_report(rows: list[dict], metrics: dict, notes_dir: Path, stubbed: bool) -> str:
    out = ["# Evaluation report", "",
           f"Run: {datetime.now(timezone.utc).isoformat(timespec='seconds')}. Questions: {len(rows)}. "
           f"Abstain threshold: {config.ABSTAIN_SCORE}, top k: {config.TOP_K}.", ""]
    if stubbed:
        out += ["> **THESE NUMBERS COME FROM STUB MODULES, NOT THE REAL SYSTEM.** Do not submit them. "
                "Set USE_STUBS=0 and run again.", ""]
    out += ["## Dataset", "",
            "11 corpus documents (10 synthetic Acme Corp policies and 1 real public employee handbook), from "
            "`mihai-chindris/policy-rag-corpus-metadata` and its companion repository, plus 5 documents written by the team.", "",
            _note(notes_dir, "dataset.md", "Person 1: why each of the 5 extra documents exists"), "",
            "| Question type | Count |", "|---|---|"]
    out += [f"| {t} | {sum(r['type'] == t for r in rows)} |" for t in TYPES]
    leak = metrics["leak_rate"]
    leak_ok = metrics["leaks_in_any_question"] == 0
    lat = metrics["latency_s"]
    out += ["", "## Metrics", "", "| Metric | Result |", "|---|---|",
            f"| Retrieval hit rate at 5 | {_fmt(metrics['retrieval_hit_rate_at_5'])} |",
            f"| Mean reciprocal rank | {_fmt(metrics['mean_reciprocal_rank'])} |",
            f"| Citation correctness | {_fmt(metrics['citation_correctness'])} |",
            f"| Grounded-answer accuracy | {_fmt(metrics['grounded_answer_accuracy'])} |",
            f"| Abstention precision | {_fmt(metrics['abstention_precision'])} |",
            f"| Abstention recall | {_fmt(metrics['abstention_recall'])} |",
            f"| False abstention rate | {_fmt(metrics['false_abstention_rate'])} |",
            f"| Version accuracy | {_fmt(metrics['version_accuracy'])} |",
            f"| Leak rate (restricted questions, must be 0) | {_fmt(leak)} {'OK' if leak_ok else '**FAIL**'} |",
            f"| Questions with any unreadable content | {metrics['leaks_in_any_question']} |",
            f"| Latency, median / slowest (s) | {lat['median']} / {lat['slowest']} |",
            f"| Questions that raised an error | {metrics['errors']} |",
            "", "## Decision match by type", "", "| Type | Matched expected decision |", "|---|---|"]
    for t in TYPES:
        group = [r for r in rows if r["type"] == t]
        out.append(f"| {t} | {sum(r['decision'] == r['expected_decision'] for r in group)}/{len(group)} |")
    out += ["", "## Failure analysis", "", "The step is assigned automatically from the recorded results.", ""]
    failures = find_failures(rows)
    out += [f"- **{f['id']}** ({f['step']}): {f['what']}. Question: \"{f['question']}\"" for f in failures] or ["No failures recorded."]
    out += ["", "## Retrieval comparison (vector only / hybrid / hybrid with reranking)", "",
            _note(notes_dir, "retrieval_comparison.md", "Person 2"),
            "", "## Limitations", "", _note(notes_dir, "limitations.md", "Person 4, with input from everyone"),
            "", "## Worked examples"]
    for title, kind in [("Directly answerable", "direct"), ("Cross-document comparison", "cross_document"),
                        ("Unanswerable", "unanswerable")]:
        row = next((r for r in rows if r["type"] == kind), None)
        out += ["", f"### {title}", "", _example(row) if row else f"No `{kind}` question in the set yet."]
    return "\n".join(out) + "\n"


# ====================================================================== main
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", default=str(ROOT / "eval" / "questions.json"))
    parser.add_argument("--out", default=str(ROOT / "eval"))
    args = parser.parse_args(argv)

    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    problems = validate_questions(questions)
    if problems:
        print("Fix these in the questions file first:\n  " + "\n  ".join(problems))
        return 1

    rows = [run_question(q) for q in questions]
    metrics = compute_metrics(rows)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps({"stubbed": backend.USING_STUBS, "metrics": metrics,
                                                  "results": rows}, indent=2), encoding="utf-8")
    (out / "report.md").write_text(build_report(rows, metrics, ROOT / "eval" / "notes", backend.USING_STUBS),
                                   encoding="utf-8")
    print(f"{len(rows)} questions. Wrote {out / 'results.json'} and {out / 'report.md'}")
    if backend.USING_STUBS:
        print("WARNING: stub modules in use; these numbers are not real.")
    if metrics["leaks_in_any_question"]:
        print(f"LEAK DETECTED in {metrics['leaks_in_any_question']} question(s).")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
