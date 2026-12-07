"""Compare three search settings on the same questions:

    vector only        Chroma similarity search
    hybrid             vector + BM25 keyword search, merged with reciprocal rank fusion
    hybrid + rerank    the above, reordered by the cross-encoder (what the app uses)

Run:  python -m policyqa.retrieval.compare [--questions eval/questions.json] [--out FILE]

With no real registry (Person 1's code not merged yet) it runs on the demo
data in stub_registry, in a temporary folder, and writes no file. Those numbers
only show the script works; run it on the real documents for the report.
"""
import argparse
import json
import re
import statistics
import tempfile
import time
from pathlib import Path

from policyqa import config
from policyqa.retrieval import search as search_module
from policyqa.retrieval import stub_registry
from policyqa.retrieval.embeddings import embed_query
from policyqa.retrieval.search import retrieve
from policyqa.schemas import User

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUESTIONS = ROOT / "eval" / "questions.json"
DEFAULT_OUT = ROOT / "eval" / "retrieval_comparison.md"

SETTINGS = {
    "Vector only": dict(use_keywords=False, use_rerank=False),
    "Hybrid": dict(use_keywords=True, use_rerank=False),
    "Hybrid + rerank": dict(use_keywords=True, use_rerank=True),
}
K = 5
ADMIN = User(user_id="compare_admin", name="Comparison", department="General", role="admin")

# Used only with the demo data, when eval/questions.json does not exist yet.
DEMO_QUESTIONS = [
    {"question": "When must expense reimbursement requests be submitted?",
     "expected_family": "ACME-FIN-001", "expected_section": "2. General Principles"},
    {"question": "Who approves expenses over $2,500?",
     "expected_family": "ACME-FIN-001", "expected_section": "3. Approval Thresholds"},
    {"question": "How much paid time off do full-time employees accrue?",
     "expected_family": "leave", "expected_section": "2. Annual Leave"},
    {"question": "How many sick days do I get?",
     "expected_family": "leave", "expected_section": "3. Sick Leave"},
    {"question": "How long must passwords be?",
     "expected_family": "security", "expected_section": "4. Passwords"},
    {"question": "How quickly must I report a security incident?",
     "expected_family": "security", "expected_section": "5. Incident Reporting"},
    {"question": "What is the operating budget for 2026?",
     "expected_family": "budget", "expected_section": "1. Annual Budget"},
    {"question": "Who must sign off on budget changes?",
     "expected_family": "budget", "expected_section": "2. Budget Changes"},
    {"question": "What is the airspeed of an unladen swallow?", "type": "unanswerable"},
    {"question": "Is the cafeteria open on weekends?", "type": "unanswerable"},
    {"question": "Are exceptions automatically approved?", "type": "unanswerable"},
]


def normalise(section: str) -> str:
    """'2. General Principles' and '2 general principles' compare equal."""
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", section.lower()).split())


def first_hit_rank(passages, family: str, section: str) -> int | None:
    """Rank (1-based) of the first passage from the expected document and section."""
    for p in passages:
        if p.doc.family_id == family and normalise(p.chunk.section) == normalise(section):
            return p.rank
    return None


def split_questions(questions: list[dict]) -> tuple[list[dict], list[dict]]:
    answerable = [q for q in questions if q.get("expected_family") and q.get("expected_section")
                  and q.get("type") not in ("unanswerable", "restricted")]
    unanswerable = [q for q in questions if q.get("type") == "unanswerable"]
    return answerable, unanswerable


def run(questions: list[dict]) -> dict:
    allowed = search_module._registry().searchable_doc_ids(ADMIN)
    answerable, unanswerable = split_questions(questions)
    results = {}
    # Load the models and embed every question once before timing, so the first
    # setting isn't charged for model loading or the Gemini call (later settings
    # would read the cached embedding anyway). Times therefore measure search only.
    retrieve("warm up", allowed, k=1)
    for q in answerable + unanswerable:
        embed_query(q["question"])
    for name, switches in SETTINGS.items():
        ranks, times, misses, top_scores = [], [], [], []
        for q in answerable:
            start = time.perf_counter()
            passages = retrieve(q["question"], allowed, k=K, **switches)
            times.append(time.perf_counter() - start)
            top_scores.append(passages[0].score if passages else 0.0)
            rank = first_hit_rank(passages, q["expected_family"], q["expected_section"])
            ranks.append(rank)
            if rank is None:
                got = [f"{p.doc.title} / {p.chunk.section}" for p in passages[:3]]
                misses.append((q["question"], f'{q["expected_family"]} / {q["expected_section"]}', got))
        row = {
            "hit@1": sum(1 for r in ranks if r == 1),
            "hit@3": sum(1 for r in ranks if r and r <= 3),
            "hit@5": sum(1 for r in ranks if r and r <= 5),
            "mrr": statistics.fmean([1 / r if r else 0.0 for r in ranks]) if ranks else 0.0,
            "median_s": statistics.median(times) if times else 0.0,
            "misses": misses,
        }
        # Only reranked scores are 0-to-1 relevance; the others are scaled ranks.
        if switches["use_rerank"]:
            row["top_scores"] = top_scores
            row["unanswerable_top_scores"] = [
                (found[0].score if found else 0.0)
                for found in (retrieve(q["question"], allowed, k=1, **switches) for q in unanswerable)
            ]
        results[name] = row
    return {"n_answerable": len(answerable), "n_unanswerable": len(unanswerable),
            "settings": results}


def report(result: dict, source: str) -> str:
    n = result["n_answerable"]
    pct = lambda x: f"{x}/{n} ({100 * x / n:.0f}%)" if n else "0/0"
    lines = [
        "# Retrieval comparison",
        "",
        f"Questions: {source}. {n} answerable, {result['n_unanswerable']} unanswerable. "
        f"Top {K} passages per search, searching all current documents as an administrator. "
        "Times exclude embedding the question, which is cached beforehand.",
        "",
        "| Setting | Hit at 1 | Hit at 3 | Hit at 5 | Mean reciprocal rank | Median seconds |",
        "|---|---|---|---|---|---|",
    ]
    for name, r in result["settings"].items():
        lines.append(f"| {name} | {pct(r['hit@1'])} | {pct(r['hit@3'])} | {pct(r['hit@5'])} "
                     f"| {r['mrr']:.2f} | {r['median_s']:.2f} |")

    reranked = result["settings"]["Hybrid + rerank"]
    if reranked.get("top_scores"):
        lines += [
            "",
            "## Reranker score gap (for the abstain threshold)",
            "",
            f"- Lowest top score on an answerable question: {min(reranked['top_scores']):.3f}",
        ]
        if reranked["unanswerable_top_scores"]:
            lines.append(f"- Highest top score on an unanswerable question: "
                         f"{max(reranked['unanswerable_top_scores']):.3f}")
        lines.append("- A threshold between these two separates them on this question set.")

    missed = {}
    for name, r in result["settings"].items():
        for question, expected, got in r["misses"]:
            missed.setdefault((question, expected, tuple(got)), []).append(name)
    lines += ["", "## Misses", ""]
    if not missed:
        lines.append("None: every setting found the expected passage in the top 5.")
    for (question, expected, got), names in missed.items():
        lines.append(f"- **{question}** expected {expected}. Missed by: {', '.join(names)}. "
                     f"Top results: {'; '.join(got) or 'none'}.")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    demo = search_module._registry() is stub_registry
    if demo:
        tmp = Path(tempfile.mkdtemp(prefix="compare_"))
        config.STORAGE_DIR, config.CHROMA_DIR = tmp, tmp / "chroma"
        stub_registry.load(stub_registry.DEMO_DOCS, stub_registry.DEMO_CHUNKS)

    path = args.questions or (DEFAULT_QUESTIONS if DEFAULT_QUESTIONS.exists() and not demo else None)
    if path:
        questions, source = json.loads(path.read_text()), str(path)
    else:
        questions, source = DEMO_QUESTIONS, "built-in demo questions over the stub data"

    text = report(run(questions), source)
    print(text)
    out = args.out or (DEFAULT_OUT if path and not demo else None)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        print(f"Written to {out}")
    elif demo:
        print("Demo data only: no file written. Run again once the real registry is merged.")


if __name__ == "__main__":
    main()
