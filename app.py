"""Policy Q&A Assistant. Run:  streamlit run app.py

Identity comes ONLY from the login (employee ID + password). Nothing typed into a question can change it.
"""
import re
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from policyqa import audit, backend
from policyqa.permissions import can_approve, can_ask, can_upload
from policyqa.schemas import User
from policyqa.ui import citation_title, highlight, passage_text_for, plain
from policyqa.users import authenticate, get_user, list_users

ROOT = Path(__file__).resolve().parent
DISCLAIMER = "Information from the documents. Not legal or compliance approval."
DEPARTMENTS = ["HR", "Finance", "Legal", "IT", "Operations", "General"]
EDITABLE_FIELDS = ["title", "policy_id", "version_label", "effective_date", "last_revised", "approved_by_in_doc"]
DECISIONS = ["answer", "answer_with_warning", "clarify", "abstain"]
MAX_UPLOAD_MB = 25
SESSION_MINUTES = 15                  # logged out after this long without a click
FIRST_DATE, LAST_DATE = date(2000, 1, 1), date(2100, 12, 31)


def doc_label(d) -> str:
    version = d.version_label or "version not stated"
    return f"{d.title} (stored version {d.version_id}, {version}, {d.status})"


def window(d) -> str:
    return f"available from {d.valid_from or 'upload'} until {d.valid_until or 'no end date'}"


# ====================================================================== Ask
def run_question(user: User, question: str) -> None:
    if not can_ask(user):
        st.error("This account cannot ask questions.")
        return
    try:
        with st.spinner("Searching the documents..."):
            result = backend.answer_question(question, user)
    except Exception as exc:                       # show the category only, never a stack trace
        st.error(f"The answer service failed ({type(exc).__name__}). Please try again.")
        return
    log_id = audit.log_answer(user, question, result)
    st.session_state["last"] = {"user_id": user.user_id, "question": question, "result": result, "log_id": log_id}
    if result.decision == "clarify":
        st.session_state["clarify"] = {"question": question, "ask": result.clarifying_question or result.answer}


def show_result(user: User, last: dict) -> None:
    result, log_id = last["result"], last["log_id"]
    st.markdown(f"**Question:** {last['question']}")
    banner = {"answer": (st.success, "Answered"), "answer_with_warning": (st.warning, "Answered with warning"),
              "clarify": (st.info, "Need more detail"), "abstain": (st.error, "Not found in documents")}
    box, label = banner[result.decision]
    box(label)
    st.write(plain(result.answer))
    if result.warnings:
        with st.container(border=True):
            st.markdown("**Warnings**")
            for warning in result.warnings:
                st.warning(plain(warning))

    citations = {c.chunk_id: c for claim in result.claims for c in claim.citations}
    if citations:
        st.markdown("**Sources**")
    for c in citations.values():
        with st.expander(citation_title(c)):
            text = passage_text_for(user, c.doc_id, c.chunk_id)
            if text is None:
                st.write("restricted passage")
                continue
            doc = backend.get_document(c.doc_id)
            st.caption(f"Effective date: {c.effective_date or 'not stated'}  ·  "
                       f"stored version {doc.version_id}, {window(doc)}")
            st.markdown(highlight(text, c.quote), unsafe_allow_html=True)   # highlight() escapes the text
            if c.quote not in text:
                st.caption("The cited quote could not be located word for word in this passage.")
    st.caption(DISCLAIMER)

    comment = st.text_input("Comment (optional)", key=f"comment_{log_id}")
    up, down, _ = st.columns([1, 1, 8])
    rating = "up" if up.button("👍", key=f"up_{log_id}") else "down" if down.button("👎", key=f"down_{log_id}") else None
    if rating:
        audit.save_feedback(log_id, rating, comment, user)
        st.success("Feedback saved.")


def page_ask(user: User) -> None:
    st.header("Ask a question")
    pending = st.session_state.get("clarify")
    if pending:
        st.info(f"Please clarify: {pending['ask']}")
        if st.button("Start a new question instead"):
            st.session_state.pop("clarify")
            st.rerun()
    with st.form("ask_form", clear_on_submit=True):
        text = st.text_area("Your reply" if pending else "Your question")
        submitted = st.form_submit_button("Ask")
    if submitted and text.strip():
        question = f"{pending['question']} {text.strip()}" if pending else text.strip()
        st.session_state.pop("clarify", None)
        run_question(user, question)
    last = st.session_state.get("last")
    if last and last["user_id"] == user.user_id:
        show_result(user, last)


# ====================================================================== Compare
def page_compare(user: User) -> None:
    st.header("Compare documents")
    docs = {d.doc_id: d for d in backend.list_documents(user)}
    if len(docs) < 2:
        st.info("You need at least two documents to compare.")
        return
    ids = list(docs)
    left, right = st.columns(2)
    a = left.selectbox("Document A", ids, format_func=lambda i: doc_label(docs[i]))
    b = right.selectbox("Document B", ids, index=1, format_func=lambda i: doc_label(docs[i]))
    if a == b:
        st.warning("Choose two different documents.")
        return
    topic = None
    if docs[a].family_id != docs[b].family_id:
        topic = st.text_input("These are different policies. Which topic should be compared?").strip()
        if not topic:
            return
    if not st.button("Compare"):
        return
    try:
        result = backend.compare_documents(a, b, user, topic)
    except PermissionError:
        st.error("You may not read one of these documents.")
        return
    audit.log_event(user, "compare", {"doc_a": a, "doc_b": b, "topic": topic})
    for warning in result.warnings:
        st.warning(warning)
    if not result.differences:
        st.info("No supported differences were found.")
        return
    st.dataframe(pd.DataFrame([{
        "Section": d.section, "Change": d.change, "Summary": d.summary,
        "Quote from A": d.citation_a.quote if d.citation_a else "",
        "Quote from B": d.citation_b.quote if d.citation_b else "",
    } for d in result.differences]), hide_index=True)
    st.caption(DISCLAIMER)


# ====================================================================== Documents
def save_upload(uploaded) -> Path:
    """Write the upload to a private temp folder under a sanitised file name."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(uploaded.name).name)
    path = Path(tempfile.mkdtemp(prefix="policy_upload_")) / name
    path.write_bytes(uploaded.getvalue())
    return path


def upload_section(user: User) -> None:
    st.subheader("Upload a document")
    uploaded = st.file_uploader("PDF, DOCX or TXT", type=["pdf", "docx", "txt"])
    if not uploaded:
        return
    if uploaded.size > MAX_UPLOAD_MB * 1_000_000:
        st.error(f"The file is larger than {MAX_UPLOAD_MB} MB.")
        return
    key = f"{user.user_id}:{uploaded.file_id}"
    if st.session_state.get("upload_key") != key:
        try:
            path = save_upload(uploaded)
            st.session_state.update(upload_key=key, upload_path=str(path), preview=backend.preview_metadata(str(path)))
        except Exception as exc:
            st.error(f"Could not read this file ({type(exc).__name__}).")
            return
    preview = st.session_state["preview"]
    existing = backend.list_documents(user)
    earlier = [d for d in existing if d.family_id == preview.get("family_id")]
    if earlier:
        latest = max(earlier, key=lambda d: d.version_id)
        st.info(f"This is a new version of **{latest.title}**. It will be stored as version {latest.version_id + 1}.")
    else:
        st.info("This looks like a new policy. It will be stored as version 1.")
    st.write("Check what was read from the file. Leave a field empty if the document does not state it.")
    with st.form("confirm_upload"):
        values = {f: st.text_input(f, value=str(preview.get(f) or ""), key=f"{f}:{key}") for f in EDITABLE_FIELDS}
        department = st.selectbox("Owner department", [d for d in DEPARTMENTS if can_upload(user, d)])
        visibility = st.selectbox("Visibility", ["everyone", "department_only"])
        left, right = st.columns(2)
        start = left.date_input("Available from", value=date.today(), min_value=FIRST_DATE, max_value=LAST_DATE)
        end = right.date_input("Available until (empty = no end date)", value=None, min_value=FIRST_DATE,
                               max_value=LAST_DATE)
        confirmed = st.form_submit_button("Confirm and upload")
    if not confirmed:
        return
    overrides = {f: v.strip() for f, v in values.items() if v.strip() != str(preview.get(f) or "")}
    valid_from = start.isoformat() if start else ""
    valid_until = end.isoformat() if end else ""
    try:
        record = backend.ingest_file(st.session_state["upload_path"], department, visibility, user, overrides or None,
                                     valid_from=valid_from, valid_until=valid_until)
    except PermissionError as exc:
        st.error(f"Upload refused: {exc}")
        return
    except ValueError as exc:                      # our own readable messages: bad dates, wrong department...
        st.error(f"Upload failed: {exc}")
        return
    except Exception as exc:
        st.error(f"Upload failed ({type(exc).__name__}).")
        return
    if record.doc_id in {d.doc_id for d in existing}:
        st.warning(f"This exact file is already stored as version {record.version_id}. Nothing was changed. "
                   "To change its dates, use 'Change dates' below.")
        return
    if backend.USING_STUBS:                        # the real intake module writes this itself
        audit.log_event(user, "upload", {"doc_id": record.doc_id, "department": department,
                                         "visibility": visibility, "status": record.status})
    messages = {"scheduled": f"It will be used from {record.valid_from}. Until then the current version stays in use.",
                "expired": "Its end date has already passed, so it will not be used in answers.",
                "unknown": "It is in use now. No version or effective date is written in it, so answers carry a warning."}
    st.success(f"Stored as version {record.version_id}. " + messages.get(record.status, "It is in use now."))


def dates_section(user: User, docs: list) -> None:
    st.subheader("Change dates")
    if not docs:
        return
    by_id = {d.doc_id: d for d in docs}
    doc_id = st.selectbox("Document", list(by_id), format_func=lambda i: doc_label(by_id[i]))
    doc = by_id[doc_id]
    with st.form("change_dates"):
        left, right = st.columns(2)
        start = left.date_input("Available from", value=date.fromisoformat(doc.valid_from) if doc.valid_from else None,
                                min_value=FIRST_DATE, max_value=LAST_DATE, key=f"from_{doc_id}")
        end = right.date_input("Available until (empty = no end date)",
                               value=date.fromisoformat(doc.valid_until) if doc.valid_until else None,
                               min_value=FIRST_DATE, max_value=LAST_DATE, key=f"until_{doc_id}")
        saved = st.form_submit_button("Save dates")
    if saved:
        values = (start.isoformat() if start else "", end.isoformat() if end else "")
        try:
            backend.set_validity(doc_id, *values, user)
        except (PermissionError, ValueError) as exc:
            st.error(str(exc))
            return
        if backend.USING_STUBS:
            audit.log_event(user, "validity_changed", {"doc_id": doc_id, "valid_from": values[0],
                                                       "valid_until": values[1]})
        st.rerun()


def page_documents(user: User) -> None:
    st.header("Documents")
    if not can_upload(user, "General"):
        st.error("Only the administrator can manage documents.")
        return
    upload_section(user)
    docs = backend.list_documents(user)        # read after the upload so a new file shows at once
    unfinished = [d for d in docs if d.status == "pending" and can_approve(user, d.department)]
    if unfinished:
        st.subheader("Not finished (indexing failed)")
    for d in unfinished:
        left, right = st.columns([6, 1])
        left.write(doc_label(d))
        if right.button("Retry", key=f"approve_{d.doc_id}"):
            try:
                backend.approve_document(d.doc_id, user)
            except Exception as exc:
                st.error(f"Still failing ({type(exc).__name__}).")
            else:
                st.rerun()
    st.subheader("All stored documents")
    st.dataframe(pd.DataFrame([{
        "Title": d.title, "Stored version": d.version_id, "Status": d.status,
        "Available from": d.valid_from or "upload", "Available until": d.valid_until or "no end date",
        "Department": d.department, "Visibility": d.visibility,
        "Version in document": d.version_label or "not stated",
        "Effective date in document": d.effective_date or "not stated", "Uploaded by": d.uploaded_by,
    } for d in sorted(docs, key=lambda d: (d.title, d.version_id))]), hide_index=True)
    dates_section(user, docs)


# ====================================================================== Audit
def page_audit(user: User) -> None:
    st.header("Audit log")
    st.caption("You see all rows." if user.role == "admin" else "You see only your own questions.")
    who = None
    if user.role == "admin":
        choice = st.selectbox("User", ["(all)"] + [u.user_id for u in list_users()])
        who = None if choice == "(all)" else choice
    decisions = st.multiselect("Decision", DECISIONS)
    rows = audit.list_answers(user, who, decisions or None)
    if not rows:
        st.info("No questions logged yet.")
    else:
        st.dataframe(pd.DataFrame(rows)[["log_id", "timestamp", "user_id", "decision", "question", "latency_ms"]],
                     hide_index=True)
        log_id = st.selectbox("Open a row", [r["log_id"] for r in rows])
        row = audit.get_answer(log_id, user)
        if row:
            show_audit_row(user, row)
    with st.expander("Uploads, approvals and comparisons"):
        st.dataframe(pd.DataFrame(audit.list_events(user)), hide_index=True)


def show_audit_row(user: User, row: dict) -> None:
    st.markdown(f"**Question:** {row['question']}")
    st.markdown(f"**Decision:** {row['decision']}  |  **Model:** {row['model']}  |  "
                f"**Prompt version:** {row['prompt_version']}  |  **Latency:** {row['latency_ms']} ms")
    if any(passage_text_for(user, i["doc_id"], i["chunk_id"]) is None for i in row["retrieved"]):
        st.warning("Answer and sources hidden: you can no longer read a document this answer used.")
        return
    st.write(plain(row["answer"]))
    for warning in row["warnings"]:
        st.warning(plain(warning))
    st.markdown("**Retrieved passages**")
    for item in row["retrieved"]:
        with st.expander(f"Rank {item['rank']}: {item['chunk_id']} (score {item['score']})"):
            text = passage_text_for(user, item["doc_id"], item["chunk_id"])
            st.text(text if text is not None else "restricted passage")
    st.markdown("**Citations**")
    st.dataframe(pd.DataFrame(row["citations"]), hide_index=True)
    st.markdown("**Feedback**")
    feedback = audit.get_feedback(row["log_id"], user)
    if feedback:
        st.dataframe(pd.DataFrame(feedback), hide_index=True)
    else:
        st.write("None yet.")


# ====================================================================== Evaluation
def page_evaluation(user: User) -> None:
    st.header("Evaluation")
    if user.role != "admin":       # the report quotes answers asked as other users, including restricted ones
        st.info("The evaluation report is available to the administrator only, because it can quote restricted documents.")
        return
    if st.button("Run evaluation"):
        with st.spinner("Running every test question..."):
            done = subprocess.run([sys.executable, str(ROOT / "eval" / "run_eval.py")], cwd=ROOT,
                                  capture_output=True, text=True, timeout=1800)
        if done.returncode == 0:
            st.success("Finished")
        else:
            st.error("Finished with problems")
        st.code((done.stdout + done.stderr)[-3000:])
    report = ROOT / "eval" / "report.md"
    if report.exists():
        st.markdown(report.read_text(encoding="utf-8"))
    else:
        st.info("No report yet. Run the evaluation.")


# ====================================================================== main
def pages_for(user: User) -> dict:
    """The administrator manages documents; everyone else asks questions."""
    if user.role == "admin":
        return {"Documents": page_documents, "Audit": page_audit, "Evaluation": page_evaluation}
    return {"Ask": page_ask, "Compare": page_compare, "Audit": page_audit}


def current_user() -> User | None:
    """Re-read from the database on every click, so a revoked or disabled account takes effect at once."""
    user_id = st.session_state.get("user_id")
    if not user_id:
        return None
    try:
        user = get_user(user_id)
    except KeyError:
        user = None
    idle = time.time() - st.session_state.get("last_seen", time.time())
    if user is None or user.account_status != "active" or idle > SESSION_MINUTES * 60:
        st.session_state.clear()
        return None
    st.session_state["last_seen"] = time.time()
    return user


def login_page() -> None:
    st.title("Policy Q&A Assistant")
    with st.form("login"):
        user_id = st.text_input("Employee ID")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")
    if submitted:
        user = authenticate(user_id.strip(), password)
        if user is None:
            st.error("Wrong employee ID or password, or the account is not active.")
            return
        st.session_state.clear()
        st.session_state["user_id"] = user.user_id
        audit.log_event(user, "login", {})
        st.rerun()


def main() -> None:
    st.set_page_config(page_title="Policy Q&A Assistant", layout="wide")
    user = current_user()
    if user is None:
        login_page()
        return
    reads = sorted({user.department, "General", *user.readable_departments})
    st.sidebar.write(f"**{user.name}** ({user.user_id})  \nDepartment: **{user.department}**  \n"
                     f"Role: **{user.role}**")
    st.sidebar.caption("Restricted documents you can read: " + ("all" if user.role == "admin" else ", ".join(reads)))
    if st.sidebar.button("Log out"):
        st.session_state.clear()          # nothing carries over to the next person
        st.rerun()
    pages = pages_for(user)
    page = st.sidebar.radio("Page", list(pages))
    if backend.USING_STUBS:
        st.sidebar.warning("Running on STUB modules: answers are fake examples.")
    pages[page](user)


main()
