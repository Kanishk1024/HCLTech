# Policy Q&A and Compliance Evidence Assistant

HCLTech hackathon, Use Case 2. Employees upload policy documents and ask questions. Every answer cites the document,
section and page it came from, and the assistant declines when the documents do not support an answer. It gives
information from the documents, not legal or compliance approval.

## Setup

Python 3.11.

```
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # Linux/macOS: cp .env.example .env   then add GEMINI_API_KEY and GEMINI_MODEL
```

## How to run

```
python scripts/seed.py            # loads data/ as the administrator
streamlit run app.py
python eval/run_eval.py           # writes eval/results.json and eval/report.md
pytest
```

The app uses the real modules. `USE_STUBS=1` in `.env` runs it against stand-ins with fake answers
(`policyqa/stubs.py`), without the seed step.

The administrator gets **Documents** (upload, version and dates), **Audit** and **Evaluation**. Employees and
department heads get **Ask**, **Compare** and **Audit** (their own questions).

Demo password for each ID in `data/users.csv` is `<ID>@Demo2026`. Set a private one with
`python -m policyqa.users password <ID>`.

## Architecture

See [system-design.html](system-design.html). Code layout: `policyqa/ingest` (intake and registry),
`policyqa/retrieval` (search), `policyqa/answer` (grounded answers), `app.py` and `policyqa/audit.py` (app and audit).
`policyqa/backend.py` is the single place where the app picks up the other modules.

## Ingestion and chunking

**TO BE WRITTEN BY Person 1.**

## Retrieval design

**TO BE WRITTEN BY Person 2.**

## Grounding and version handling

**TO BE WRITTEN BY Person 3.**

## Security assumptions

- **Identity** comes only from the login. Text typed into the question box cannot change the user or what they can
  read. Employees are in `storage/users.db`; passwords are stored as salted scrypt hashes, and five wrong attempts
  lock an account for 15 minutes. A session ends after 15 minutes without a click. There is no single sign-on.
- A person has one home department and may be granted **reading** of more. Extra grants never allow upload or
  approval. Flagged and disabled accounts can do nothing.
- **Access is decided in code** (`policyqa/permissions.py`), never by the model.

| Role | Can read | Upload and set dates | Ask questions |
|---|---|---|---|
| Employee, department head | own and granted departments, General, any `everyone` document | no | yes |
| Administrator | all | yes | no |

## Versions and availability dates

- Each upload of the same policy (same policy ID or title) gets the next **version number**: 1, 2, 3. This is the
  system's own number, separate from any version written inside the document.
- The administrator sets **available from** and **available until** (empty = no end; the end day still counts).
- Answers use the latest version that has started. A future version waits until its start date.
- If the latest version has expired, nothing from that policy is used. An older version does not come back.
- Employees cannot read a version that has not started or has expired, including through Compare and the audit log.

- **Audit log** (`storage/audit.db`) stores chunk IDs, never passage text or quotes. When the Audit page shows a
  passage it re-checks `can_read` for the viewer, otherwise it shows "restricted passage".
- An answer's text can contain restricted facts, so each log row is visible only to the asker and the administrator.
- The evaluation report quotes answers asked as different users, so its page is administrator only.
- Document text is HTML-escaped before it is highlighted on screen.

## Reproducing an answer

Each log row keeps the question, the retrieved chunk IDs with scores, the model name and the prompt version. With the
document's file hash from the registry and temperature 0 for every model call, a reviewer can re-run the answer.

## Privacy

Use only public or synthetic documents. With Gemini enabled, document text (for embeddings) and questions with the
retrieved passages (for answers) are sent to Google's API. `.env` and `storage/` are not committed.

## Local fallback

Gemini is the default for the model and embeddings. Ollama `qwen2.5:3b` and `BAAI/bge-small-en-v1.5` are the backups
when Gemini is unreachable or rate-limited; `USE_LOCAL_MODELS=1` forces them.

## Evaluation

`eval/questions.json` holds the test questions; reference answers are written by a person reading the documents.

| Field | Meaning |
|---|---|
| `id`, `question`, `ask_as` | identifier, text, demo user who asks |
| `type` | `direct`, `cross_document`, `unanswerable`, `version_trap`, `conflict`, `ambiguous`, `restricted` |
| `expected_decision` | `answer`, `answer_with_warning`, `clarify` or `abstain` |
| `expected_family`, `expected_section` | where the answer is (a string, or a list for cross-document) |
| `must_include` | strings the answer has to contain (required for answerable questions) |
| `must_not_include` | optional: for `version_trap`, the old value |
| `reference_answer` | for the human reader |

Hand-written report sections go in `eval/notes/`: `dataset.md`, `retrieval_comparison.md`, `limitations.md`.
