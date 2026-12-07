# Person 1 handoff: document intake and registry

## Current completion

The intake implementation and full 16-document dataset are prepared in the actual repository. This is **Person 1's module, not an integrated Q&A application**. See `verification.json` for the latest observed test and pinned-environment result.

- Corpus: all 11 original PDFs downloaded through the user's terminal, unchanged. This session's own outbound GitHub/PyPI requests remain denied.
- Extra fixtures: all five generated. Expense v2 preserves the actual full original policy text except for two context-qualified body facts and explicitly stated synthetic header edits.
- `dataset_status.json` is the machine-readable inventory, hashes, missing-file list and validation state.
- Required environment: repository `.venv` uses Python 3.11.9 and the unchanged pinned team requirements. Verification records each installed version rather than assuming installation succeeded.
- Provisional verification environment: `../.venv-check`, Python 3.13.5 with already installed system packages; this is explicitly **not** the required/pinned environment.
- Git: the actual repository is now cloned in `HCLTech`. Branch `p1` starts from shared setup commit `9d68720`, before Person 2's `ecaf880` embedding commit. The initial clone exposed only `p2`; the user has since fetched `p3-answer`, `P3` and `p4`. No `main` ref was present. Person 2's branch remains intact. Local milestone commits are recorded in `git log`; nothing is pushed or merged.

## Run setup from your own PowerShell

The commands below are intended for your terminal, which has already authenticated GitHub successfully. They do not bypass this agent's sandbox.

```powershell
cd "C:\Users\KARTIK GEHLOT\Downloads\HCL_Tech\HCLTech"
py -3.11 --version
powershell -ExecutionPolicy Bypass -File .\data\setup.ps1
```

If Python 3.11 is absent, install it using the Python installer before running setup. The setup script preserves an existing `.venv`, validates its interpreter, installs the supplied pinned requirements, downloads only PDF data, generates the fifth fixture, validates the dataset, and runs the module tests. It does **not** reset storage, execute the downloaded project's code, start Ollama, download model weights, or make Git changes. Importing intake also requires no Gemini key.

The prepared files have been transferred to the actual clone after checking its instructions and shared contract. No AGENTS.md was present. Person 2's retrieval module is outside this branch and was neither overwritten nor executed. Continue work in this repository, not the earlier parent-folder staging copy.

```powershell
.\.venv\Scripts\python.exe -m data.prepare_dataset --download
.\.venv\Scripts\python.exe scripts/seed.py --check-only
.\.venv\Scripts\python.exe scripts/seed.py
.\.venv\Scripts\python.exe -m pytest tests/test_ingest.py -q -ra --basetemp=.setup/pytest
.\.venv\Scripts\python.exe -m data.update_flowchart
```

The ordinary seed command intentionally clears only the verified project `storage/` directory. Run it for demo initialization, not against a teammate's live session: it also clears generated audit/index storage under that directory. Every document is validated before any deletion, and linked reset targets are refused, including Windows junctions on Python 3.11. Seeds reproduce document IDs, chunk contents and status transitions, not wall-clock timestamps. See the verification report for actual corpus seeding results.

## Shared-contract changes approved by the user

The user approved these changes in the plan. They are listed here for coordination, not silently hidden in Person 1's module. No messages have been sent to teammates.

1. `User.readable_departments: list[Department] = []` adds explicit extra department read grants. Existing callers with four User fields still work.
2. `User.account_status` is `active` (default), `flagged`, or `disabled`. `can_read`, `can_upload` and `can_approve` deny flagged/disabled users before every role check, including admin.
3. Additional read grants never grant upload/approval power. Upload uses home department + General; heads approve their home department; active admins retain the original broad powers.
4. Approving a pending version supersedes both current and unknown predecessors in that family. Pending documents are never searchable, including historical searches.
5. Pending metadata is visible only to its uploader and authorized approvers. Userless getters are internal; never expose them through unauthenticated routes.
6. Minimal `config.py` defines `ROOT_DIR`, `STORAGE_DIR`, `REGISTRY_DB`, upload size, and the contract's Gemini environment values. It reads `.env` without printing it. Local models remain disabled.

Share this exact schema/permission delta with Person 4 before integration. Do not maintain competing permission implementations. Existing SQLite document/chunk field shapes and all eight intake function signatures remain unchanged.

## Person 2: retrieval integration

Important: existing Person 2 commit `ecaf880` calls local embeddings unconditionally in `embed_documents`, even when Gemini is enabled, and falls back to a local model in `embed_query`. This conflicts with the no-local-model requirement. That code has not been executed or changed here. Person 2 must make local inference explicitly opt-in before wiring intake to that implementation; `USE_LOCAL_MODELS=0` alone does not currently prevent its downloads.

- `index_chunks(chunks)` is imported lazily. If the module is truly absent, an explicit standalone warning is emitted. Missing dependencies or exceptions inside an existing module propagate.
- New records/chunks are saved as pending before indexing so the indexer can resolve document metadata from the registry. Read content via internal `get_document` / `get_chunks`; do not require a new ID to be searchable during indexing.
- An installed indexer must return the exact number of indexed chunks. Partial/failed indexing leaves the replacement pending and preserves the old current version. Retry through authorized approval. Superseded chunks remain indexed for historical comparisons.
- Enforce `searchable_doc_ids(user, include_superseded)` on both retrieval branches before returning any text. Re-read registry status; do not trust cached metadata embedded in the search index.
- The standalone missing-module path does not create an index or prove search works.
- The existing repository intentionally ignores `*.pdf`. Original PDFs remain local download artifacts; the committed manifest, generator and recorded hashes describe how to obtain them. The four independent synthetic extras are committed. Verify redistribution rights before changing the PDF ignore rule.

## Person 4: app and users integration

- `data/users.csv` contains synthetic profiles, not passwords. `data/user_fixtures.py` reads it without editing your `policyqa/users.py`.
- The provided six permission flags lacked a header. The explicitly documented demo default is **General, HR, Finance, Legal, IT, Operations**, with `1` granting extra reading and `0` adding no grant. The blank administrator ID is assigned `ADMIN001`; Sameer's home department is Finance and Isha's is HR. These assignments are synthetic defaults, not verified real employee records.
- A separate account status blocks all access and upload. Do not treat department membership flags as an account-issue flag.
- Resolve users from server-owned login state, not user-submitted chat text or file headers. Demo profiles are not production authentication.
- Apply current authorization to file downloads, previews, comparisons and audit/history reads. Private source snapshots are under generated storage, not public static hosting.
- Duplicate bytes return the existing permitted record and do not silently change metadata/visibility. Restricted duplicates cannot be disclosed by re-uploading into General.
- Overrides accept metadata strings only; they cannot change role, status, department, visibility, or approval identity. File visibility is selected separately by an authorized uploader. Replacement uploads cannot change family ownership or widen restricted visibility; approval is not an ACL-management API.
- Audit hooks pass IDs/status only, never passage text or source file paths. The audit service remains your responsibility.

## Planted facts for evaluation

| Fixture | Fact / section | Expected behavior |
|---|---|---|
| Original expense PDF | 30-day deadline; $500 threshold, per specification | Extract from source; do not assume a version number |
| Expense v2 | 45-day deadline; $750 threshold; Version 2; effective July 1, 2026 | Pending for ordinary uploader, supersedes predecessor after approval |
| Quick guide | Section 2: 60 calendar days | Flag disagreement with the applicable Finance policy; do not silently combine |
| Offsite guidelines | No policy ID, version or effective date | Unknown status, searchable with a warning |
| Finance SOP | Section 2: budget worksheet and cost centre; section 3: Finance head review | Visible only to Finance, explicitly granted readers and active admin |
| Legal SOP | Section 2: counterparty and governing-law review; section 3: escalate nonstandard liability | Visible only to Legal, explicitly granted readers and active admin |

The v2 transformer verifies the original ID/date and exactly one context-qualified occurrence of each expected body fact. The real source contains FIVE `$500` occurrences: only section 3's pre-approval sentence changes. The approval table, home-office stipend, routing rule and corporate-card eligibility amounts stay unchanged. The submission deadline is in section 2. The running banner "Official Policy Document" is ignored for title metadata only and retained in the source text. `dataset_status.json` records the actual spans and section labels. Preserve attribution from the source metadata project; its metadata MIT license is not automatically a license to redistribute every PDF.

The real expense PDF has six pages, despite the catalogue's approximate three. The DOCX retains all 159 extracted lines and uses a compact landscape/two-column layout to target the requested short fixture length. Word-rendered pagination is not certified: the installed Word application's automation server is unavailable in this sandbox (COM logon-session error). The four independent fixtures are short. DOCX citations correctly use page 0 and section/passage references, never invented rendered page numbers.

## README-ready implementation note

Intake supports text PDFs, DOCX and UTF-8 text. PDFs are loaded page by page with LangChain's PyMuPDFLoader; PyMuPDF detects table regions and renders each row with ` | ` separators while retaining surrounding text. Extraction does not repair clipped cells. DOCX paragraphs and tables remain in document order, and heading styles become section boundaries. PDF pages are 1-based; DOCX/TXT use page 0. Scanned/image-only inputs without extractable text are rejected; no OCR model is downloaded.

Metadata comes from explicit header lines and stated version markers. Missing or incomplete dates remain empty; revisions do not manufacture a version number. Authorized uploader corrections are validated. Chunking uses numbered or styled headings; oversized sections use the agreed LangChain 2,400-character splitter and 200-character overlap. Chunk strings are exact substrings of the documented loader representation, including its table-row serialization, so quote checks use the same text that retrieval receives. SQLite retains immutable source hashes, version records and chunks. New files are current/unknown; replacements await approval unless the uploader can approve. Index publication precedes status activation, approval supersedes prior current/unknown versions, and every search must use the current permission-filtered ID list.

## Local commit milestones

| Branch | Milestone | Gate |
|---|---|---|
| p1 | Dataset/setup and approved shared delta | Generated fixtures validated; source corpus remains explicitly incomplete |
| p1 | Loaders, metadata, chunker | Parsing tests pass on Python 3.11 with pinned packages |
| p1 | Registry and public APIs | Approval/permissions/idempotency/failure tests pass |
| p1 | Seed, block flowchart and handoff | 16-document preflight and complete test suite pass |

Stage named files explicitly. Never stage `.env`, `.venv*`, storage, unrelated screenshots or another teammate's work. Do not push or merge.

After a new verification run, maintain the evidence artifacts with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_ingest.py -q -ra --basetemp=.setup/pytest --junitxml=data/docs/pytest-results.xml
.\.venv\Scripts\python.exe -m data.record_verification
.\.venv\Scripts\python.exe -m data.update_flowchart
```

The recorder checks the Python executable embedded in the pytest report, every direct pinned requirement, zero failures/skips, and the validated dataset inventory. It cannot turn a provisional run into an acceptance pass merely by being invoked with another interpreter. `seed-results.json` separately records actual two-run source-corpus repeatability. Source corpus PDFs and generated storage remain ignored by Git.
