# Person 4: App, Audit Log and Evaluation

Read `team/00_shared_contract.md` first. It has the data shapes, access rules and function names this document refers to.

## Your job in one sentence

Build what the judges see and read: the app they click through, the audit log that makes every answer reproducible, the evaluation report with real numbers, and the README. You are also the integration owner who commits the shared files and merges the four branches.

This covers FR-08 (feedback and audit), FR-09 (evaluation metrics), the log side of FR-07 (no restricted passages in logs) and all four items under "Expected Submission".

## What you own

```
policyqa/schemas.py, config.py, permissions.py   shared files, copied from the contract
policyqa/users.py      demo users
policyqa/audit.py      audit log and feedback
app.py                 Streamlit app
eval/questions.json    test questions with reference answers
eval/run_eval.py       metrics script
eval/report.md         the evaluation report
README.md, requirements.txt, .gitignore, .env.example
tests/test_app.py
```

## Functions you deliver

With the exact signatures in the shared contract: `log_answer`, `log_event`, `save_feedback` in `policyqa/audit.py`, and `list_users`, `get_user` in `policyqa/users.py`.

## Tasks, in order

### 1. Shared files, first 30 minutes

Commit these to `main` before anything else, because the other three are waiting for them:

- `policyqa/schemas.py` and `policyqa/permissions.py`, copied exactly from the shared contract.
- `policyqa/config.py`: loads `.env` with `python-dotenv`. Exposes `GEMINI_API_KEY`, `GEMINI_MODEL`, `EMBED_MODEL`, `USE_LOCAL_MODELS`, the storage paths (`storage/registry.db`, `storage/audit.db`, `storage/chroma/`), `TOP_K = 6` and `ABSTAIN_SCORE = 0.35` (Person 3 will tune this).
- `requirements.txt` from the install command in the contract, `.env.example`, and a `.gitignore` covering `.env`, `storage/` and `.venv/`.

### 2. Demo users (`users.py`)

A fixed list, no passwords. One employee and one head for each of HR, Finance, Legal, IT and Operations, plus one Enterprise Administrator: 11 users. Give them plain IDs such as `hr_employee`, `finance_head`, `admin`.

### 3. Audit log (`audit.py`)

SQLite at `storage/audit.db`.

Table `answers`, one row per question:

| Column | Content |
|---|---|
| `log_id` | auto-increment |
| `timestamp`, `user_id`, `department`, `role` | who asked and when |
| `question` | the question text |
| `decision` | answer, answer_with_warning, clarify or abstain |
| `answer` | the answer text shown |
| `retrieved` | JSON list of `{chunk_id, doc_id, score, rank}` for every passage search returned |
| `citations` | JSON list of `{chunk_id, doc_id, title, version_label, section, page}` |
| `warnings` | JSON list |
| `model`, `prompt_version`, `latency_ms` | for reproducing the answer |

Table `events`: `timestamp, user_id, event, detail` (JSON). Used for uploads, approvals, refused uploads and comparisons.

Table `feedback`: `log_id, reviewer_id, rating` (`up` or `down`), `comment, timestamp`.

Rules:

- Do not store passage text or quotes. Store chunk IDs. When the audit page needs to show a passage, it fetches it with `get_chunks` and shows it only if `can_read(viewer, doc)` is true. Otherwise it shows "restricted passage".
- The answer text is stored, and it can contain restricted facts. So a row is visible only to the user who asked and to the administrator.
- Reproducibility: chunk IDs plus the document's file hash, the model name, the prompt version and temperature 0 are enough to re-run an answer. Say this in the README.

### 4. The app (`app.py`)

Streamlit, one file, with a sidebar and five pages.

**Sidebar:** a "Log in as" picker over `list_users()`. It shows the current user's department and role. This is the only place identity comes from. Nothing typed in the chat can change it.

**Ask**
- A question box. On submit: `result = answer_question(question, user)`, then `log_id = log_answer(user, question, result)`.
- A coloured label for the decision: Answered, Answered with warning, Need more detail, Not found in documents.
- The answer text, then any warnings in a visible box.
- Citations: one expander per citation titled "<title>, <version or 'version not stated'>, <section>, page <n>". Inside, the full passage with the quote highlighted.
- Thumbs up, thumbs down and a comment box, calling `save_feedback`.
- A fixed line under every answer: "Information from the documents. Not legal or compliance approval."
- For `clarify`, show the clarifying question and let the user answer it. Send the original question and the reply together as the next question.

**Compare**
- Pick two documents from `list_documents(user)`. If they share a `family_id`, compare versions. Otherwise ask for a topic.
- Call `compare_documents` and show a table: section, change, summary, quote from A, quote from B.

**Documents**
- A table of `list_documents(user)`: title, department, visibility, version, effective date, status, uploaded by.
- Upload: `st.file_uploader` for PDF, DOCX and TXT. Save the file to a temporary path, call `preview_metadata`, and show the fields in an editable form with a department picker (only departments where `can_upload` is true) and a visibility picker. On confirm, call `ingest_file`.
- Show the result plainly: "Indexed and searchable", or "Pending approval because a version of this policy already exists".
- For pending documents the user may approve, an Approve button calling `approve_document`.
- Catch `PermissionError` and show a clear message.

**Audit**
- The administrator sees all rows. Everyone else sees only their own.
- Filters for user and decision. Selecting a row shows the retrieved passages (through the access check above), the citations and any feedback.

**Evaluation**
- Shows the latest `eval/report.md` and a button that runs `eval/run_eval.py`.

### 5. Test questions (`eval/questions.json`)

About 30 questions. Read the documents yourself and write the reference answers by hand. Do not generate them with the model you are testing. Ask Person 1 for the facts planted in the five extra documents.

```json
{
  "id": "q01",
  "type": "direct",
  "ask_as": "hr_employee",
  "question": "From what amount are original receipts required?",
  "reference_answer": "For all expenses of $25 and above.",
  "must_include": ["$25"],
  "expected_family": "ACME-FIN-001",
  "expected_section": "2. General Principles",
  "expected_decision": "answer"
}
```

Aim for this mix:

| Type | Count | What it tests |
|---|---|---|
| `direct` | 12 | One clear answer in one document. Spread across all five departments. |
| `cross_document` | 4 | Needs two documents, or a comparison. |
| `unanswerable` | 6 | Sounds plausible but is not in any document. Expected decision `abstain`. |
| `version_trap` | 3 | The answer changed between v1 and v2. Must give the v2 value. |
| `conflict` | 2 | Two documents disagree. Expected decision `answer_with_warning`. |
| `ambiguous` | 2 | Expected decision `clarify`. |
| `restricted` | 3 | Asked as a user who may not read the document. Expected `abstain`, and no restricted chunk anywhere in the result. |

The companion repository of the dataset has an `evaluation/eval_questions.json` you can read for ideas. Check its licence before copying anything, and write your own reference answers.

### 6. Metrics script (`eval/run_eval.py`)

Runs every question as its `ask_as` user and writes `eval/results.json` and `eval/report.md`.

| Metric | How it is computed |
|---|---|
| Retrieval hit rate at 5 | Share of answerable questions where a passage from `expected_family` and `expected_section` is in the top 5 |
| Mean reciprocal rank | Average of 1 / rank of the first correct passage |
| Citation correctness | Share of citations that point to the expected document and section |
| Grounded-answer accuracy | Share of answerable questions where the decision is an answer and every `must_include` string appears in it |
| Abstention precision and recall | Of the times it abstained, how many should have. Of the times it should have, how many it did. |
| False abstention rate | Share of answerable questions it wrongly declined |
| Version accuracy | Share of `version_trap` questions answered with the current value |
| Leak rate | Share of `restricted` questions where any passage or citation comes from a document the user fails `can_read` on. This must be 0. |
| Latency | Median and slowest seconds per question |

The report must also contain, because the brief asks for them:

- A description of the dataset: 11 corpus documents and 5 written by us, with why each of the 5 exists.
- A failure analysis: the 3 to 5 worst misses, with the question, what went wrong, and at which step (search, evidence check, generation, citation check).
- Person 2's comparison of vector-only, hybrid, and hybrid with reranking.
- Limitations, honestly stated. For example: small synthetic corpus, numeric-only conflict detection in code, tables partly cut off in the source PDFs, free-tier rate limits.
- The three worked examples with their full output and citations: directly answerable, cross-document comparison, unanswerable.

### 7. README

Sections the brief requires: what it is, setup, how to run (`python scripts/seed.py`, then `streamlit run app.py`), architecture (link `system-design.html`), ingestion and chunking strategy (from Person 1), retrieval design (from Person 2), grounding and version handling (from Person 3), security assumptions, privacy, and how the local fallback works. Each of the other three owes you a half-page note. Collect them.

### 8. Integration

You merge the branches at each stage. After each merge, run `python scripts/seed.py`, then `pytest`, then click through the app as three users: `hr_employee`, `finance_head`, `admin`.

## Working before the others are ready

Write a stub `answer_question` that returns three canned `AnswerResult` objects (an answer with two citations, an abstain, a clarify), and stubs for `list_documents`, `preview_metadata`, `ingest_file` and `compare_documents`. Build the whole app and the metrics script against the stubs, then swap in the real imports.

## Tests (`tests/test_app.py`)

- `log_answer` writes a row, and the row contains no passage text.
- A non-admin user listing the audit log gets only their own rows.
- `save_feedback` attaches to the right `log_id`.
- The metrics functions give the right numbers on a small hand-made results list. Include a case with a leak and check the leak rate is above 0.
- `can_read`, `can_upload` and `can_approve` match the table in the shared contract for every role.

## Done when

- A fresh clone, the install command, `python scripts/seed.py` and `streamlit run app.py` give a working app.
- The demo runs without errors: ask a direct question and open the citation, ask an unanswerable one, upload v2 as an employee and see it pending, approve it as the head and see the answer change, compare v1 and v2, ask about a restricted document as the wrong user, then show the audit row.
- `eval/report.md` has real numbers, a leak rate of 0, the failure analysis and the three worked examples.
- The README covers every section listed above.
