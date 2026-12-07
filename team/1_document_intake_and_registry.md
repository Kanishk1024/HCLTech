# Person 1: Document Intake and Registry

Read `team/00_shared_contract.md` first. It has the data shapes, access rules and function names this document refers to.

## Your job in one sentence

Turn an uploaded PDF, DOCX or text file into a registry row (what the document is, which version, who may see it) and a list of chunks (one per section) that the rest of the system can search and cite.

This covers FR-01 (ingestion), the storage side of FR-04 (version awareness) and the upload side of FR-07 (access controls).

## What you own

```
policyqa/ingest/
  loaders.py     file -> list of (page_number, text)
  metadata.py    text -> title, policy ID, version, dates
  chunker.py     pages -> list[Chunk]
  registry.py    SQLite tables and queries
  api.py         the functions other people call
data/policies/   the 11 corpus PDFs
data/extra/      five extra documents you write
data/manifest.csv
scripts/seed.py
tests/test_ingest.py
```

## Functions you deliver

All in `policyqa/ingest/api.py`, with the exact signatures in the shared contract: `preview_metadata`, `ingest_file`, `approve_document`, `get_document`, `get_chunks`, `list_documents`, `list_versions`, `searchable_doc_ids`.

## Tasks, in order

### 1. Get the data

Download the 11 PDFs from the `docs/` folder of https://github.com/chindris-mihai-alexandru/policy-rag-app into `data/policies/`. Write `data/manifest.csv` with columns `filename, department, visibility`. Use the dataset's category as the department and `everyone` as the visibility for all 11.

### 2. Loaders (`loaders.py`)

- **PDF:** LangChain's `PyMuPDFLoader` gives one document per page with the page number. Keep page numbers 1-based.
- **Tables:** in these PDFs a table comes out one cell per line, which destroys its meaning ("Up to $100" on one line, "Direct manager" on the next). Use PyMuPDF's `page.find_tables()` and write each row as one line, cells joined with ` | `. Some cells are cut off in the source PDF itself ("Department he"). Leave them as they are. Do not complete them.
- **DOCX:** use `python-docx` directly so you can read heading styles. DOCX has no pages, so `page` is 0.
- **Text:** plain read, UTF-8. `page` is 0.
- Reject any other file type with a clear error.

### 3. Metadata (`metadata.py`)

Read these from the first page with regular expressions:

| Field | Where it comes from |
|---|---|
| `title` | first heading line, with a leading "Acme Corp - " removed; fall back to the file name |
| policy ID | `Policy ID:` line |
| `version_label` | a `Version:` line, or `v2` / `version 2.1` in the title or file name; otherwise empty |
| `effective_date` | `Effective Date:` line, parsed with `python-dateutil` to ISO format |
| `last_revised` | `Last Revised:` line |
| `approved_by_in_doc` | `Approved By:` line |

Rules:

- `family_id` is the policy ID if there is one, otherwise a slug of the title with any version text removed. Two versions of the same policy must get the same `family_id`.
- If the regular expressions find nothing, you may ask Gemini to extract the fields as structured output, but tell it to return empty strings when a value is not in the text. Then check each returned value actually appears in the document before accepting it.
- Never guess. A missing value stays an empty string.
- `preview_metadata(path)` returns these fields as a dict so the app can show them to the uploader, who may correct them. The corrections come back as `overrides` in `ingest_file`.

### 4. Chunking (`chunker.py`)

- Split on section headings. For the Acme documents a heading matches `^\d+(\.\d+)*\.?\s+\S` at the start of a line ("3. Approval Thresholds", "4.1 Air Travel"). For DOCX use heading styles.
- One chunk per section, so a citation points at a real clause.
- If a section is longer than about 2,400 characters, split it with LangChain's `RecursiveCharacterTextSplitter` (chunk size 2,400, overlap 200). Every piece keeps the same `section` label.
- If a file has no headings at all (the 40-page public handbook has unnumbered headings, and text files may have none), fall back to the same splitter over the whole text with `section` set to the nearest heading-like line, or empty.
- `page` is the page where the chunk starts.
- `chunk_id` is `f"{doc_id}#{index:03d}"`.
- `text` is the raw extracted text. Do not add the title to it or tidy it.

### 5. Registry (`registry.py`)

SQLite database at `storage/registry.db` with two tables:

- `documents`: one row per uploaded file, with the fields of `DocumentRecord`.
- `chunks`: `chunk_id, doc_id, section, page, text`.

`doc_id` is the first 12 hex characters of the file's SHA-256. Uploading the exact same file twice returns the existing record and does not create a duplicate.

### 6. `ingest_file`, step by step

1. Check `can_upload(uploader, department)`. If false, call `log_event(uploader, "upload_refused", {...})` and raise `PermissionError`.
2. A document in `General` always gets visibility `everyone`.
3. Load, read metadata, apply `overrides`.
4. Decide the status:
   - No existing document with this `family_id`: `current` if an effective date or version was found, otherwise `unknown`.
   - An existing document with this `family_id`: `pending`, unless `can_approve(uploader, department)` is true, in which case approve it straight away.
5. Chunk and save.
6. If the status is not `pending`, call Person 2's `index_chunks(chunks)`.
7. `log_event(uploader, "upload", {...})` and return the record.

### 7. `approve_document`

1. Check `can_approve(approver, doc.department)`, otherwise raise `PermissionError`.
2. Set the document to `current`, with `approved_by` and `approved_at`.
3. Set every other `current` document in the same family to `superseded`.
4. Call `index_chunks` for the newly approved document. Superseded documents stay in the index, because `searchable_doc_ids` is what hides them.

### 8. Read functions

- `searchable_doc_ids(user, include_superseded=False)`: IDs of documents where `can_read` is true and the status is `current` or `unknown`, plus `superseded` when asked. `pending` documents are never searchable. Every search in the system goes through this function, so test it carefully.
- `list_documents(user)`: documents the user can read, plus their own pending uploads, plus pending documents they may approve.
- `list_versions(family_id, user)`: all readable versions of one policy, newest effective date first.

### 9. Write five extra documents (`data/extra/`)

The corpus has no versions, conflicts or restricted documents, and the demo and evaluation need them. Keep each to one or two pages, in the same header style as the Acme PDFs. Add each to `data/manifest.csv`.

| File | Department, visibility | Purpose |
|---|---|---|
| `expense-reimbursement-policy-v2.docx` | Finance, everyone | The full text of the original policy with the same policy ID `ACME-FIN-001`, a later effective date, `Version: 2`, and exactly two facts changed: the submission deadline from 30 to 45 calendar days, and the pre-approval threshold from $500 to $750. Everything else stays word for word. Used for the version and comparison demos. |
| `travel-and-expense-quick-guide.docx` | General, everyone | A short guide with a date that says reimbursement requests are due within 60 days. It contradicts the Finance policy (30 days in version 1, 45 in version 2). Used for the conflict demo. |
| `team-offsite-guidelines.txt` | General, everyone | No policy ID, no version, no date. Used for the unknown-status demo. |
| `finance-budget-approval-sop.docx` | Finance, department_only | A restricted document. Used for the access demo. |
| `legal-contract-review-sop.docx` | Legal, department_only | A second restricted document, so Legal has one too. |

Tell Person 4 exactly which facts you planted (old and new values, section numbers), because the evaluation questions depend on them.

### 10. `scripts/seed.py`

Empties `storage/`, then ingests everything in the manifest as the administrator. Ingest the v1 expense policy before v2 so that v2 supersedes it. Running it twice must give the same result.

## Working before the others are ready

- Person 2's `index_chunks` may not exist yet. Import it inside a `try`, and if the import fails, print a note and carry on.
- Person 4's `log_event` may not exist yet. Do the same.
- You need `schemas.py` and `permissions.py`. If Person 4 has not committed them, copy them from the shared contract.

## Tests (`tests/test_ingest.py`)

- The expense policy PDF gives title "Expense Reimbursement Policy", family `ACME-FIN-001`, effective date `2026-01-01`, department Finance.
- Its chunks include one with section "3. Approval Thresholds", and that chunk's text has a table row on one line.
- A text file with no metadata gets status `unknown` and empty version and date.
- An HR employee uploading to Finance raises `PermissionError`.
- An HR employee uploading v2 of an existing HR policy gets `pending`, and it is not in `searchable_doc_ids`.
- After a head approves it, v2 is `current`, v1 is `superseded`, and only v2 is in `searchable_doc_ids`.
- A Finance `department_only` document is in `searchable_doc_ids` for a Finance employee and the administrator, and not for an HR employee.
- Uploading the same file twice gives one record.

## Done when

- `python scripts/seed.py` loads all 16 documents without errors.
- All the tests above pass.
- Person 2 can call `get_chunks` and `searchable_doc_ids`, and Person 4 can call `preview_metadata`, `ingest_file`, `approve_document` and `list_documents` from the app.
- You have written a half-page note for the README: how files are parsed, how chunks are made, how versions are decided.
