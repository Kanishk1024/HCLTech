"""Record observed test, dataset, interpreter and pinned-package status; no model calls."""
import importlib.metadata
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def record() -> dict:
    dataset = json.loads((ROOT / "data/dataset_status.json").read_text(encoding="utf-8"))
    xml = ROOT / "data/docs/pytest-results.xml"
    suite = ET.parse(xml).getroot().find("testsuite")
    if suite is None:
        raise ValueError("No pytest suite found in the JUnit report")
    properties = {p.attrib["name"]: p.attrib["value"] for p in suite.findall("properties/property")}
    total, skipped, failures, errors = (int(suite.attrib[k]) for k in ("tests", "skipped", "failures", "errors"))
    pins, mismatches = {}, []
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s#]+)", line.strip())
        if not match:
            continue
        name, expected = match.groups()
        try:
            actual = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            actual = "not installed"
        pins[name] = {"required": expected, "actual": actual}
        if actual != expected:
            mismatches.append(name)
    tests_match_runtime = properties.get("python_executable", "").casefold() == str(Path(sys.executable)).casefold()
    branch_result = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, capture_output=True, text=True)
    history = subprocess.run(["git", "log", "-5", "--oneline"], cwd=ROOT, capture_output=True, text=True)
    result = {
        "dataset_complete": dataset["complete"],
        "dataset_files_present": dataset["present_documents"],
        "dataset_files_expected": 16,
        "verification_python": sys.version.split()[0],
        "verification_executable": sys.executable,
        "required_python": "3.11",
        "junit_python": properties.get("python_version", "not recorded"),
        "test_report_matches_runtime": tests_match_runtime,
        "tests_passed": total - skipped - failures - errors,
        "tests_skipped": skipped, "tests_failed": failures, "tests_errors": errors,
        "skip_reasons": [n.text or n.attrib.get("message", "") for n in suite.findall("testcase/skipped")],
        "package_pins": pins, "mismatched_pins": mismatches,
        "branch": branch_result.stdout.strip(),
        "recent_commits_at_verification": history.stdout.splitlines(),
        "model_weights_downloaded_by_intake": False,
        "scope": "Person 1 only; retrieval, answer generation and application integration remain separate",
    }
    result["module_acceptance_complete"] = bool(
        dataset["complete"] and sys.version_info[:2] == (3, 11) and tests_match_runtime
        and total > 0 and not any((skipped, failures, errors, mismatches))
    )
    (ROOT / "data/docs/verification.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Intake acceptance complete: {result['module_acceptance_complete']}; "
          f"{result['tests_passed']} passed, {skipped} skipped")
    return result


if __name__ == "__main__":
    raise SystemExit(0 if record()["module_acceptance_complete"] else 1)
