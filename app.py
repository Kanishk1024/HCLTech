"""Policy Q&A Assistant. Run:  streamlit run app.py

Identity comes ONLY from logging in with a user ID and password. Nothing typed into a question can change it.
Only the administrator can upload documents and read the audit log.
"""
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

import time

from policyqa import audit, auth, backend
from policyqa.permissions import can_approve, can_upload
from policyqa.schemas import User
from policyqa.ui import citation_title, highlight, passage_text_for
from policyqa.users import get_user, list_users

MAX_FAILED_LOGINS = 5
LOCKOUT_SECONDS = 60

ROOT = Path(__file__).resolve().parent
DISCLAIMER = "Information from the documents. Not legal or compliance approval."
DEPARTMENTS = ["HR", "Finance", "Legal", "IT", "Operations", "General"]
EDITABLE_FIELDS = ["title", "family_id", "version_label", "effective_date", "last_revised", "approved_by_in_doc"]
DECISIONS = ["answer", "answer_with_warning", "clarify", "abstain"]
MAX_UPLOAD_MB = 25


def doc_label(d) -> str:
    version = d.version_label or "version not stated"
    return f"{d.title} ({version}, {d.effective_date or 'no date'}, {d.status})"


# ====================================================================== Ask
def run_question(user: User, question: str) -> None:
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
    st.write(result.answer)
    if result.warnings:
        with st.container(border=True):
            st.markdown("**Warnings**")
            for warning in result.warnings:
                st.warning(warning)

    citations = {c.chunk_id: c for claim in result.claims for c in claim.citations}
    if citations:
        st.markdown("**Sources**")
    for c in citations.values():
        with st.expander(citation_title(c)):
            text = passage_text_for(user, c.doc_id, c.chunk_id)
            if text is None:
                st.write("restricted passage")
                continue
            st.caption(f"Effective date: {c.effective_date or 'not stated'}")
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
    st.write("Check what was read from the file. Leave a field empty if the document does not state it.")
    with st.form("confirm_upload"):
        values = {f: st.text_input(f, value=str(preview.get(f) or ""), key=f"{f}:{key}") for f in EDITABLE_FIELDS}
        department = st.selectbox("Owner department", [d for d in DEPARTMENTS if can_upload(user, d)])
        visibility = st.selectbox("Visibility", ["everyone", "department_only"])
        confirmed = st.form_submit_button("Confirm and upload")
    if not confirmed:
        return
    overrides = {f: v.strip() for f, v in values.items() if v.strip() != str(preview.get(f) or "")}
    try:
        record = backend.ingest_file(st.session_state["upload_path"], department, visibility, user, overrides or None)
    except PermissionError as exc:
        audit.log_event(user, "upload_refused", {"department": department, "file": uploaded.name})
        st.error(f"Upload refused: {exc}")
        return
    except Exception as exc:
        st.error(f"Upload failed ({type(exc).__name__}).")
        return
    audit.log_event(user, "upload", {"doc_id": record.doc_id, "department": department,
                                     "visibility": visibility, "status": record.status})
    if record.status == "pending":
        st.warning("Pending approval because a version of this policy already exists.")
    elif record.status == "unknown":
        st.success("Indexed and searchable. No version or effective date was found, so answers will carry a warning.")
    else:
        st.success("Indexed and searchable.")


def page_documents(user: User) -> None:
    st.header("Documents")
    if user.role == "admin":
        upload_section(user)
    else:
        st.caption("Only the administrator can upload documents.")
    docs = backend.list_documents(user)        # read after the upload so a new file shows at once
    waiting = [d for d in docs if d.status == "pending" and can_approve(user, d.department)]
    if waiting:
        st.subheader("Waiting for your approval")
    for d in waiting:
        left, right = st.columns([6, 1])
        left.write(f"{doc_label(d)}, uploaded by {d.uploaded_by}")
        if right.button("Approve", key=f"approve_{d.doc_id}"):
            try:
                backend.approve_document(d.doc_id, user)
            except PermissionError as exc:
                audit.log_event(user, "approve_refused", {"doc_id": d.doc_id})
                st.error(f"Approval refused: {exc}")
            else:
                audit.log_event(user, "approve", {"doc_id": d.doc_id})
                st.rerun()
    st.subheader("Documents you can see")
    st.dataframe(pd.DataFrame([{
        "Title": d.title, "Department": d.department, "Visibility": d.visibility,
        "Version": d.version_label or "not stated", "Effective date": d.effective_date or "not stated",
        "Status": d.status, "Uploaded by": d.uploaded_by,
    } for d in docs]), hide_index=True)


# ====================================================================== Audit
def page_audit(user: User) -> None:
    st.header("Audit log")
    if user.role != "admin":
        st.info("The audit log is available to the administrator only.")
        return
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
    st.write(row["answer"])
    for warning in row["warnings"]:
        st.warning(warning)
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


# ====================================================================== login
SESSION_KEYS = ("last", "clarify", "upload_key", "upload_path", "preview")


def login_screen() -> None:
    st.title("Policy Q&A Assistant")
    locked_until = st.session_state.get("locked_until", 0)
    if time.time() < locked_until:
        st.error(f"Too many failed attempts. Try again in {int(locked_until - time.time()) + 1} seconds.")
        return
    with st.form("login"):
        user_id = st.text_input("User ID")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in")
    if not submitted:
        return
    user = auth.authenticate(user_id, password)
    if user is None:
        failures = st.session_state.get("failed_logins", 0) + 1
        st.session_state["failed_logins"] = failures
        try:
            audit.log_event(get_user(user_id.strip()), "login_failed", {})
        except KeyError:
            pass  # unknown ID: nothing to attach the event to
        if failures >= MAX_FAILED_LOGINS:
            st.session_state.update(failed_logins=0, locked_until=time.time() + LOCKOUT_SECONDS)
        st.error("Wrong user ID or password.")
        return
    for key in SESSION_KEYS:
        st.session_state.pop(key, None)
    st.session_state.update(user_id=user.user_id, failed_logins=0)
    audit.log_event(user, "login", {})
    st.rerun()


def logout() -> None:
    for key in SESSION_KEYS + ("user_id",):
        st.session_state.pop(key, None)


# ====================================================================== main
PAGES = {"Ask": page_ask, "Compare": page_compare, "Documents": page_documents,
         "Audit": page_audit, "Evaluation": page_evaluation}
ADMIN_ONLY_PAGES = {"Audit", "Evaluation"}


def main() -> None:
    st.set_page_config(page_title="Policy Q&A Assistant", layout="wide")
    user_id = st.session_state.get("user_id")
    if not user_id:
        login_screen()
        return
    try:
        user = get_user(user_id)
    except KeyError:                       # the account was removed while logged in
        logout()
        st.rerun()
    st.sidebar.write(f"**{user.name}**  \nDepartment: **{user.department}**  \nRole: **{user.role}**")
    if st.sidebar.button("Log out"):
        audit.log_event(user, "logout", {})
        logout()
        st.rerun()
    pages = [p for p in PAGES if user.role == "admin" or p not in ADMIN_ONLY_PAGES]
    page = st.sidebar.radio("Page", pages)
    if backend.USING_STUBS:
        st.sidebar.warning("Running on STUB modules: answers are fake examples.")
    PAGES[page](user)


main()
