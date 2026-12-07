"""Person 1 acceptance and regression tests. No external models or API calls."""
import hashlib
import sys
from pathlib import Path
import types
import xml.etree.ElementTree as ET
import zipfile

import pytest

from data.prepare_dataset import expense_v2_text, prepare, write_docx
from data.user_fixtures import load_users
from policyqa import config
from policyqa.ingest import api, registry
from policyqa.ingest.chunker import chunk_pages
from policyqa.ingest.loaders import LoadedPage, _pdf_page_text, load_file
from policyqa.ingest.metadata import apply_overrides, extract_metadata, parse_date, title_family
from policyqa.permissions import can_approve, can_read, can_upload
from policyqa.schemas import User

REAL_INDEX_CHUNKS = api._index_chunks


@pytest.fixture(scope="session", autouse=True)
def verification_provenance(record_testsuite_property):
    record_testsuite_property("python_executable", sys.executable)
    record_testsuite_property("python_version", sys.version.split()[0])

ROOT = Path(__file__).resolve().parents[1]
ADMIN = User(user_id="A", name="Admin", department="General", role="admin")
HR = User(user_id="HR1", name="HR employee", department="HR", role="employee")
FIN = User(user_id="FIN1", name="Finance employee", department="Finance", role="employee")
HEAD = User(user_id="H", name="HR head", department="HR", role="head")


@pytest.fixture(autouse=True)
def isolated_registry(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REGISTRY_DB", tmp_path / "storage" / "registry.db")
    monkeypatch.setattr(config, "STORAGE_DIR", tmp_path / "storage")
    monkeypatch.setattr(api, "_index_chunks", lambda chunks: None)
    monkeypatch.setattr(api, "_log_event", lambda *args: None)


def policy(tmp_path, name="policy.txt", *, family="TEST-HR", date="January 1, 2026", version="", body="Keep receipts."):
    text = f"Acme Corp - Test Policy\nPolicy ID: {family}\n"
    if date:
        text += f"Effective Date: {date}\n"
    if version:
        text += f"Version: {version}\n"
    text += "1. Purpose\n" + body + "\n"
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("value,expected", [
    ("January 1, 2026", "2026-01-01"), ("2026-07-01", "2026-07-01"),
    ("2026", ""), ("January 2026", ""), ("2026-02-30", ""), ("", ""),
])
def test_complete_dates_only(value, expected):
    assert parse_date(value) == expected


def test_metadata_does_not_invent_version(tmp_path):
    path = policy(tmp_path)
    meta = api.preview_metadata(path)
    assert meta["title"] == "Test Policy"
    assert meta["effective_date"] == "2026-01-01"
    assert meta["family_id"] == "TEST-HR"
    assert meta["version_label"] == ""


def test_pdf_running_banner_is_not_the_document_title():
    text = "Acme Corp - Official Policy Document\nAcme Corp - Expense Reimbursement Policy\nPolicy ID: ACME-FIN-001\n"
    assert extract_metadata(text, "expense.pdf")["title"] == "Expense Reimbursement Policy"


def test_metadata_version_normalization():
    assert title_family("Remote Work Policy v2.1") == "remote-work-policy"
    meta = extract_metadata("Remote Work Policy\n1. Scope\nStaff", "remote-work-policy-v2.docx")
    assert meta["version_label"] == "2"
    assert meta["family_id"] == "remote-work-policy"
    assert extract_metadata("", "empty.txt")["title"] == "empty"


def test_overrides_validate_fields_and_keep_family_consistent():
    meta = extract_metadata("Test Policy", "test.txt")
    assert apply_overrides(meta, {"policy_id": "NEW-ID"})["family_id"] == "NEW-ID"
    with pytest.raises(ValueError):
        apply_overrides(meta, {"role": "admin"})
    with pytest.raises(ValueError):
        apply_overrides(meta, {"effective_date": "2026"})
    with pytest.raises(ValueError):
        apply_overrides(meta, {"family_id": "unrelated"})


def test_raw_section_text_and_ids():
    raw = "Header\n1. Purpose\n  Keep  spaces.\n2. Rules\nDo not alter.\n"
    chunks = chunk_pages([LoadedPage(1, raw)], "abc")
    assert [c.chunk_id for c in chunks] == ["abc#000", "abc#001", "abc#002"]
    assert chunks[1].section == "1. Purpose"
    assert chunks[1].text == "1. Purpose\n  Keep  spaces.\n"
    assert all(c.text in raw for c in chunks)


def test_chunk_order_past_three_digit_ids(tmp_path):
    source = tmp_path / "many-sections.txt"
    source.write_text("\n".join(f"{i}. Section\nEvidence {i}." for i in range(1, 1005)), encoding="utf-8")
    doc = api.ingest_file(str(source), "General", "everyone", ADMIN)
    chunks = api.get_chunks(doc.doc_id)
    assert len(chunks) == 1004
    assert [c.chunk_id for c in chunks] == [f"{doc.doc_id}#{i:03d}" for i in range(len(chunks))]


def test_pdf_start_page_and_docx_heading_offsets():
    chunks = chunk_pages([LoadedPage(1, "1. Intro\nFirst\n"), LoadedPage(2, "2. Rules\nSecond\n")], "p")
    assert [c.page for c in chunks] == [1, 2]
    chunks = chunk_pages([LoadedPage(0, "Unnumbered\nBody\n", [(0, "Unnumbered")])], "d")
    assert chunks[0].section == "Unnumbered" and chunks[0].page == 0


def test_long_sections_preserve_substrings():
    pytest.importorskip("langchain_text_splitters")
    text = "1. Long Section\n" + "Repeat  these words.\n" * 500
    chunks = chunk_pages([LoadedPage(1, text)], "long")
    assert len(chunks) > 1
    assert all(c.section == "1. Long Section" and c.text in text and len(c.text) <= 2400 for c in chunks)


def test_unknown_file_is_searchable_with_no_invented_metadata(tmp_path):
    path = tmp_path / "offsite.txt"
    path.write_text("Team Offsite Guidelines\nDiscuss plans with your manager.\n", encoding="utf-8")
    doc = api.ingest_file(str(path), "General", "department_only", ADMIN)
    assert doc.status == "unknown" and doc.visibility == "everyone"
    assert doc.version_label == doc.effective_date == ""
    assert doc.doc_id in api.searchable_doc_ids(HR)


def test_hr_cannot_upload_to_finance_and_audit_has_no_passage(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(api, "_log_event", lambda *args: events.append(args))
    with pytest.raises(PermissionError):
        api.ingest_file(policy(tmp_path), "Finance", "everyone", HR)
    assert events[0][1:] == ("upload_refused", {"department": "Finance"})


def test_new_version_replaces_old_and_history_stays_searchable(tmp_path):
    old = api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    new = api.ingest_file(policy(tmp_path, "v2.txt", version="2", date="July 1, 2026"), "HR", "everyone", ADMIN)
    assert (old.version_id, new.version_id) == (1, 2)
    assert new.status == "current" and new.approved_by == ADMIN.user_id
    assert api.get_document(old.doc_id).status == "superseded"
    assert api.searchable_doc_ids(HR) == [new.doc_id]
    assert set(api.searchable_doc_ids(HR, True)) == {old.doc_id, new.doc_id}
    assert api.list_versions(old.family_id, HR)[0].doc_id == new.doc_id
    for user in (HR, HEAD):
        with pytest.raises(PermissionError):
            api.ingest_file(policy(tmp_path, "v3.txt", version="3"), "HR", "everyone", user)


def test_unknown_predecessor_is_superseded(tmp_path):
    old = api.ingest_file(policy(tmp_path, date=""), "HR", "everyone", ADMIN)
    assert old.status == "unknown"
    new = api.ingest_file(policy(tmp_path, "v2.txt", version="2"), "HR", "everyone", ADMIN)
    assert new.status == "current" and api.get_document(old.doc_id).status == "superseded"
    assert api.searchable_doc_ids(HR) == [new.doc_id]


def test_same_title_new_id_is_still_a_new_version(tmp_path):
    old = api.ingest_file(policy(tmp_path, family=""), "HR", "everyone", ADMIN)
    new = api.ingest_file(policy(tmp_path, "new.txt", family="NEW-ID", version="2"), "HR", "everyone", ADMIN)
    assert new.family_id == old.family_id and new.version_id == 2


def test_restricted_finance_visibility_and_extra_read_grant(tmp_path):
    doc = api.ingest_file(policy(tmp_path), "Finance", "department_only", ADMIN)
    multi = HR.model_copy(update={"readable_departments": ["Finance"]})
    assert doc.doc_id in api.searchable_doc_ids(FIN)
    assert doc.doc_id in api.searchable_doc_ids(ADMIN)
    assert doc.doc_id in api.searchable_doc_ids(multi)
    assert doc.doc_id not in api.searchable_doc_ids(HR)
    assert not can_upload(multi, "Finance")
    assert not can_approve(multi, "Finance")


@pytest.mark.parametrize("status", ["flagged", "disabled"])
@pytest.mark.parametrize("user", [HR, ADMIN])
def test_account_blocking_precedes_every_role(tmp_path, status, user):
    doc = api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    blocked = user.model_copy(update={"account_status": status})
    assert not can_read(blocked, doc) and not can_upload(blocked, "General")
    assert not can_approve(blocked, "HR")
    assert api.list_documents(blocked) == api.searchable_doc_ids(blocked, True) == []
    with pytest.raises(PermissionError):
        api.ingest_file(doc.source_file, "General", "everyone", blocked)


def test_duplicate_immutable_snapshot_and_hash(tmp_path):
    path = policy(tmp_path)
    doc = api.ingest_file(path, "HR", "everyone", ADMIN)
    assert doc.doc_id == hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]
    assert api.ingest_file(path, "HR", "everyone", ADMIN) == doc
    assert len(api.list_documents(ADMIN)) == 1
    Path(path).write_text("modified by the uploader", encoding="utf-8")
    assert "Keep receipts." in Path(doc.source_file).read_text(encoding="utf-8")


def test_duplicate_does_not_reveal_restricted_record(tmp_path):
    path = policy(tmp_path)
    api.ingest_file(path, "Finance", "department_only", ADMIN)
    with pytest.raises(PermissionError):
        api.ingest_file(path, "General", "everyone", HR)


def test_family_cannot_change_department_or_expand_visibility(tmp_path):
    api.ingest_file(policy(tmp_path), "Finance", "department_only", ADMIN)
    with pytest.raises(ValueError, match="owner department"):
        api.ingest_file(policy(tmp_path, "new.txt", version="2"), "HR", "everyone", ADMIN)
    with pytest.raises(ValueError, match="widen"):
        api.ingest_file(policy(tmp_path, "new.txt", version="2"), "Finance", "everyone", ADMIN)


def test_index_failure_does_not_displace_current(tmp_path, monkeypatch):
    old = api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    def broken(chunks):
        raise RuntimeError("index unavailable")
    monkeypatch.setattr(api, "_index_chunks", broken)
    with pytest.raises(RuntimeError, match="index unavailable"):
        api.ingest_file(policy(tmp_path, "new.txt", version="2"), "HR", "everyone", ADMIN)
    assert api.get_document(old.doc_id).status == "current"
    pending = [d for d in api.list_documents(ADMIN) if d.status == "pending"]
    assert len(pending) == 1 and pending[0].doc_id not in api.searchable_doc_ids(ADMIN, True)


def test_cannot_reapprove_superseded_version(tmp_path):
    old = api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    api.ingest_file(policy(tmp_path, "new.txt", version="2"), "HR", "everyone", ADMIN)
    with pytest.raises(ValueError, match="Only pending"):
        api.approve_document(old.doc_id, ADMIN)


def test_transaction_rollback(tmp_path):
    with pytest.raises(RuntimeError):
        with registry.connection() as db:
            db.execute("CREATE TABLE temporary_marker (id TEXT)")
            db.execute("INSERT INTO temporary_marker VALUES ('x')")
            raise RuntimeError("rollback")
    with registry.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM temporary_marker").fetchone()[0] == 0


def test_missing_module_fallback_is_narrow(monkeypatch):
    def absent(name):
        raise ModuleNotFoundError(name=name)
    monkeypatch.setattr(api, "import_module", absent)
    with pytest.warns(RuntimeWarning, match="Standalone"):
        assert api._optional_module("policyqa.retrieval.api") is None
    def missing_dependency(name):
        raise ModuleNotFoundError(name="some_dependency")
    monkeypatch.setattr(api, "import_module", missing_dependency)
    with pytest.raises(ModuleNotFoundError):
        api._optional_module("policyqa.retrieval.api")


def test_loader_rejects_empty_and_unsupported_files(tmp_path):
    source = tmp_path / "empty.txt"
    source.write_text("  \n", encoding="utf-8")
    with pytest.raises(ValueError, match="No extractable"):
        load_file(str(source))
    source = tmp_path / "bad.csv"
    source.write_text("a,b", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported"):
        load_file(str(source))
    for extension, message in (("pdf", "signature"), ("docx", "package")):
        path = tmp_path / f"bad.{extension}"
        path.write_text("not a real document", encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            load_file(str(path))


def test_docx_fixture_round_trip_and_heading_style(tmp_path):
    pytest.importorskip("docx")
    source = tmp_path / "example.docx"
    write_docx(source, "Example Policy\n1. Rules\nKeep  spaces.")
    page = load_file(str(source))[0]
    assert page.page == 0 and "Keep  spaces." in page.text
    assert (15, "1. Rules") in page.headings


def test_pdf_table_rows_and_clipped_cells_are_not_completed(tmp_path):
    pdf = pytest.importorskip("pymupdf")
    with pdf.open() as document:
        page = document.new_page()
        page.insert_text((40, 35), "3. Approval Thresholds")
        for y in (50, 80, 110):
            page.draw_line((40, y), (440, y))
        for x in (40, 240, 440):
            page.draw_line((x, 50), (x, 110))
        for pos, text in [((50, 70), "Amount"), ((250, 70), "Approver"),
                          ((50, 100), "Up to $100"), ((250, 100), "Department he")]:
            page.insert_text(pos, text)
        text = _pdf_page_text(page, page.get_text())
        # PyMuPDF versions may detect extra empty columns; the evidence cells
        # must still share one row, without repairing clipped source text.
        row = next(line for line in text.splitlines() if "Up to $100" in line)
        assert " | " in row and "Department he" in row
        assert "Department head" not in text
        assert text.count("Up to $100") == 1


def test_fixture_generation_is_deterministic_and_honest(tmp_path):
    first = prepare(data_dir=tmp_path)
    hashes = {r["filename"]: r["sha256"] for r in first["files"]}
    second = prepare(data_dir=tmp_path)
    assert hashes == {r["filename"]: r["sha256"] for r in second["files"]}
    assert first["complete"] is False and first["present_documents"] == 4
    assert len(first["missing"]) == 12
    source = tmp_path / "extra" / "finance-budget-approval-sop.docx"
    with zipfile.ZipFile(source) as z:
        root = ET.fromstring(z.read("word/document.xml"))
        assert "Finance reviewers" in "".join(root.itertext())


def test_v2_only_changes_the_two_body_facts_and_explicit_headers():
    original = """Acme Corp - Expense Reimbursement Policy
Policy ID: ACME-FIN-001
Effective Date: January 1, 2026
Last Revised: January 1, 2026
Approved By: Synthetic Owner
2. Submission
Submit within 30 calendar days.
3. Approval Thresholds
Pre-approval is required above $500.
4. Other
Keep all other wording exactly.
"""
    changed, edits = expense_v2_text(original)
    assert [(e["old"], e["new"]) for e in edits] == [("30 calendar days", "45 calendar days"), ("$500", "$750")]
    assert edits[1]["section"] == "3. Approval Thresholds"
    reversed_body = changed.split("2. Submission", 1)[1].replace("45 calendar days", "30 calendar days").replace("$750", "$500")
    assert reversed_body == original.split("2. Submission", 1)[1]
    with pytest.raises(ValueError, match="unambiguous"):
        expense_v2_text(original + "Submit another request within 30 calendar days.\n")


def test_v2_preserves_unrelated_dollar_amounts_and_time_limits():
    text = """Acme Corp - Official Policy Document
Acme Corp - Expense Reimbursement Policy
Policy ID: ACME-FIN-001
Effective Date: January 1, 2026
2. General Principles
Reimbursement requests must be submitted within 30 calendar days of incurring the expense.
3. Approval Thresholds
$101 - $500 | Direct manager + Departme
Pre-approval is required for all anticipated expenses over $500.
8. Home Office Expenses
One-time $500 home office setup stipend.
9. Approval Workflow
For amounts over $500, route to additional approvers.
10. Corporate Cards
Expenses exceeding $500 per month on average.
"""
    changed, edits = expense_v2_text(text)
    assert changed.count("$500") == 4 and changed.count("$750") == 1
    assert "$101 - $500 | Direct manager + Departme" in changed
    assert "One-time $500 home office setup stipend." in changed
    assert [e["section"] for e in edits] == ["2. General Principles", "3. Approval Thresholds"]


def test_synthetic_user_mapping():
    users = {u.user_id: u for u in load_users()}
    assert len(users) == 12
    assert users["E1001"].department == "Finance"
    assert users["E1004"].readable_departments == ["General", "HR", "Finance", "IT"]
    assert users["D1001"].role == "admin" and not can_upload(users["D1001"], "General")


def test_upload_size_and_visibility_validation(tmp_path, monkeypatch):
    source = policy(tmp_path)
    with pytest.raises(ValueError, match="visibility"):
        api.ingest_file(source, "HR", "guessed", ADMIN)
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 4)
    with pytest.raises(ValueError, match="file-size"):
        api.ingest_file(source, "HR", "everyone", ADMIN)


def test_only_the_admin_sees_an_unfinished_upload(tmp_path, monkeypatch):
    def broken(chunks):
        raise RuntimeError("index unavailable")
    monkeypatch.setattr(api, "_index_chunks", broken)
    with pytest.raises(RuntimeError):
        api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    assert [d.status for d in api.list_documents(ADMIN)] == ["pending"]
    assert api.list_documents(HR) == api.list_documents(HEAD) == []
    assert api.list_documents(ADMIN.model_copy(update={"account_status": "flagged"})) == []


def test_dates_decide_which_version_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "today", lambda: "2026-06-01")
    old = api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    new = api.ingest_file(policy(tmp_path, "v2.txt", version="2"), "HR", "everyone", ADMIN,
                          valid_from="2026-07-01", valid_until="2026-07-31")
    assert new.status == "scheduled" and api.searchable_doc_ids(HR, True) == [old.doc_id]
    monkeypatch.setattr(registry, "today", lambda: "2026-07-01")         # first day: takes over by itself
    assert api.searchable_doc_ids(HR) == [new.doc_id]
    monkeypatch.setattr(registry, "today", lambda: "2026-07-31")         # last day still counts
    assert api.searchable_doc_ids(HR) == [new.doc_id]
    monkeypatch.setattr(registry, "today", lambda: "2026-08-01")         # expired: the old one does NOT return
    assert api.searchable_doc_ids(HR) == []
    assert api.get_document(new.doc_id).status == "expired" and not can_read(HR, api.get_document(new.doc_id))


def test_only_admin_changes_dates_and_bad_dates_are_refused(tmp_path):
    doc = api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    with pytest.raises(PermissionError):
        api.set_validity(doc.doc_id, "", "2026-01-01", HEAD)
    with pytest.raises(ValueError):
        api.set_validity(doc.doc_id, "2026-02-01", "2026-01-01", ADMIN)
    with pytest.raises(ValueError):
        api.set_validity(doc.doc_id, "01/02/2026", "", ADMIN)
    assert api.set_validity(doc.doc_id, "", "2000-01-01", ADMIN).status == "expired"
    assert api.searchable_doc_ids(HR) == []


def test_a_registry_from_before_versions_existed_still_opens(tmp_path):
    api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN)
    with registry.connection() as db:
        for column in ("version_id", "valid_from", "valid_until"):
            db.execute(f"ALTER TABLE documents DROP COLUMN {column}")
    new = api.ingest_file(policy(tmp_path, "v2.txt", version="2"), "HR", "everyone", ADMIN)
    assert new.version_id == 2


def test_general_head_cannot_approve_general_and_invalid_department_denied():
    head = User(user_id="G", name="General Head", department="General", role="head")
    assert not can_approve(head, "General")
    assert not can_upload(ADMIN, "Unrecognized") and not can_approve(ADMIN, "Unrecognized")


def test_partial_index_count_is_a_failure(monkeypatch):
    monkeypatch.setattr(api, "_optional_module", lambda name: types.SimpleNamespace(index_chunks=lambda chunks: 0))
    with pytest.raises(RuntimeError, match="every chunk"):
        REAL_INDEX_CHUNKS([object()])


def test_upload_audit_has_ids_not_source_text(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(api, "_log_event", lambda *args: events.append(args))
    doc = api.ingest_file(policy(tmp_path, body="Sensitive synthetic text"), "HR", "department_only", ADMIN)
    detail = events[0][2]
    assert detail["doc_id"] == doc.doc_id and detail["chunk_ids"]
    assert "Sensitive synthetic text" not in str(detail)


def test_bad_overrides_do_not_publish_a_record(tmp_path):
    with pytest.raises(ValueError, match="override"):
        api.ingest_file(policy(tmp_path), "HR", "everyone", ADMIN, {"status": "current"})
    assert api.list_documents(ADMIN) == []


def test_seed_repeatability_with_isolated_fake_corpus(tmp_path, monkeypatch):
    """Tests seed mechanics only; fake PDFs stay in tmp_path, never in data/policies."""
    from scripts import seed
    from data.prepare_dataset import CORPUS
    data_dir = tmp_path / "data"
    (data_dir / "policies").mkdir(parents=True)
    prepare(data_dir=data_dir)
    (data_dir / "users.csv").write_bytes((ROOT / "data" / "users.csv").read_bytes())
    original = """Acme Corp - Expense Reimbursement Policy
Policy ID: ACME-FIN-001
Effective Date: January 1, 2026
Last Revised: January 1, 2026
2. Submission
Submit within 30 calendar days.
3. Approval Thresholds
Pre-approval above $500.
"""
    for i, (name, _) in enumerate(CORPUS):
        body = original if name == "expense-reimbursement-policy.pdf" else f"Policy {i}\nPolicy ID: TEST-{i}\n1. Scope\nSynthetic test content.\n"
        (data_dir / "policies" / name).write_text("%PDF-TEST-ONLY\n" + body, encoding="utf-8")
    text, _ = expense_v2_text(original)
    write_docx(data_dir / "extra" / "expense-reimbursement-policy-v2.docx", text)
    def fake_loader(path):
        source = Path(path)
        if source.suffix == ".docx":
            with zipfile.ZipFile(source) as z:
                node = ET.fromstring(z.read("word/document.xml"))
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            raw = "\n".join("".join(t.text or "" for t in p.findall(".//w:t", ns)) for p in node.findall(".//w:p", ns)) + "\n"
            return [LoadedPage(0, raw)]
        raw = source.read_text(encoding="utf-8")
        if source.suffix == ".pdf":
            raw = raw.split("\n", 1)[1]
        return [LoadedPage(1 if source.suffix == ".pdf" else 0, raw)]
    monkeypatch.setattr(seed, "ROOT", tmp_path)
    monkeypatch.setattr(seed, "load_file", fake_loader)
    monkeypatch.setattr(api, "load_file", fake_loader)
    first = seed.rebuild(data_dir, config.STORAGE_DIR)
    state1 = [(d.doc_id, d.status, [c.model_dump() for c in api.get_chunks(d.doc_id)]) for d in api.list_documents(ADMIN)]
    second = seed.rebuild(data_dir, config.STORAGE_DIR)
    state2 = [(d.doc_id, d.status, [c.model_dump() for c in api.get_chunks(d.doc_id)]) for d in api.list_documents(ADMIN)]
    assert first["seeded_documents"] == second["seeded_documents"] == 16
    assert first["document_ids"] == second["document_ids"] and state1 == state2


def test_seed_preflight_missing_file_preserves_storage(tmp_path, monkeypatch):
    from scripts.seed import rebuild
    data_dir = tmp_path / "data"
    prepare(data_dir=data_dir)
    storage = tmp_path / "storage"
    storage.mkdir()
    sentinel = storage / "keep.txt"
    sentinel.write_text("do not delete", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="Dataset incomplete"):
        rebuild(data_dir, storage)
    assert sentinel.read_text(encoding="utf-8") == "do not delete"


def test_seed_rejects_reset_outside_project(tmp_path, monkeypatch):
    from scripts import seed
    storage = tmp_path / "outside" / "storage"
    storage.mkdir(parents=True)
    marker = storage / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(seed, "preflight", lambda _: [])
    monkeypatch.setattr(seed, "load_users", lambda _: [ADMIN])
    monkeypatch.setattr(seed, "ROOT", tmp_path / "project")
    monkeypatch.setattr(config, "STORAGE_DIR", storage)
    monkeypatch.setattr(config, "REGISTRY_DB", storage / "registry.db")
    with pytest.raises(ValueError, match="escapes"):
        seed.rebuild(tmp_path / "data", storage)
    assert marker.read_text(encoding="utf-8") == "keep"


def test_seed_detects_windows_junction_without_python312_api():
    from scripts.seed import _is_linked
    fake = types.SimpleNamespace(lstat=lambda: types.SimpleNamespace(st_mode=0, st_file_attributes=0x400))
    assert _is_linked(fake)


def test_real_expense_pdf_matches_specification():
    path = ROOT / "data" / "policies" / "expense-reimbursement-policy.pdf"
    if not path.exists():
        pytest.skip("Original expense PDF not downloaded; corpus acceptance remains incomplete")
    pytest.importorskip("langchain_community")
    meta = api.preview_metadata(str(path))
    assert meta["title"] == "Expense Reimbursement Policy"
    assert meta["family_id"] == "ACME-FIN-001" and meta["effective_date"] == "2026-01-01"
    doc = api.ingest_file(str(path), "Finance", "everyone", ADMIN)
    approval = [c for c in api.get_chunks(doc.doc_id) if c.section == "3. Approval Thresholds"]
    assert approval and any(" | " in c.text for c in approval)


def test_full_corpus_preflight():
    from scripts.seed import preflight
    if len(list((ROOT / "data" / "policies").glob("*.pdf"))) != 11:
        pytest.skip("Full source corpus unavailable; full 16-document preflight not satisfied")
    pytest.importorskip("docx")
    pytest.importorskip("langchain_community")
    assert len(preflight(ROOT / "data")) == 16
