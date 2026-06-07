"""
Papyrus Dashboard — batch upload + live pipeline monitor on a single page.
"""
from __future__ import annotations

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import time
import uuid
from datetime import datetime, timezone

import requests
import streamlit as st

from api.config import settings
from api.database import SessionLocal
from api.models import Document, DocumentStatus
from workers.stream_consumer import stream_lag

st.set_page_config(page_title="Papyrus", page_icon="📄", layout="wide")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

STATUS_COLORS: dict[str, str] = {
    "pending":     "#6c757d",
    "parsing":     "#0d6efd",
    "parsed":      "#0dcaf0",
    "summarizing": "#fd7e14",
    "summarized":  "#ffc107",
    "vectorizing": "#6f42c1",
    "vectorized":  "#198754",
    "complete":    "#198754",
    "failed":      "#dc3545",
}

_STAGE_MAP: dict[str, dict] = {
    "pending":     {"parse": "waiting", "summarize": "waiting",  "vectorize": "waiting"},
    "parsing":     {"parse": "running", "summarize": "waiting",  "vectorize": "waiting"},
    "parsed":      {"parse": "done",    "summarize": "waiting",  "vectorize": "waiting"},
    "summarizing": {"parse": "done",    "summarize": "running",  "vectorize": "running"},
    "summarized":  {"parse": "done",    "summarize": "done",     "vectorize": "running"},
    "vectorizing": {"parse": "done",    "summarize": "done",     "vectorize": "running"},
    "vectorized":  {"parse": "done",    "summarize": "done",     "vectorize": "done"},
    "complete":    {"parse": "done",    "summarize": "done",     "vectorize": "done"},
    "failed":      {"parse": "error",   "summarize": "error",    "vectorize": "error"},
}

TERMINAL = {"complete", "failed", "vectorized"}

# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def fetch_documents() -> list[Document]:
    db = SessionLocal()
    try:
        return db.query(Document).order_by(Document.created_at.desc()).limit(200).all()
    finally:
        db.close()


def fetch_docs_by_ids(doc_ids: list[str]) -> dict[str, Document]:
    db = SessionLocal()
    try:
        docs = db.query(Document).filter(Document.id.in_([uuid.UUID(d) for d in doc_ids])).all()
        return {str(d.id): d for d in docs}
    finally:
        db.close()


def fetch_stream_metrics() -> list[dict]:
    return [
        {"stream": settings.stream_parse,    "group": settings.consumer_group_parser,
         **stream_lag(settings.stream_parse,    settings.consumer_group_parser)},
        {"stream": settings.stream_summarize, "group": settings.consumer_group_summarizer,
         **stream_lag(settings.stream_summarize, settings.consumer_group_summarizer)},
        {"stream": settings.stream_vectorize, "group": settings.consumer_group_vectorizer,
         **stream_lag(settings.stream_vectorize, settings.consumer_group_vectorizer)},
    ]

# ---------------------------------------------------------------------------
# HTML helpers
# ---------------------------------------------------------------------------

def _worker_pill(label: str, state: str) -> str:
    if state == "done":
        bg, fg, icon = "#198754", "white", "✓"
    elif state == "running":
        bg, fg, icon = "#0d6efd", "white", "●"
    elif state == "error":
        bg, fg, icon = "#dc3545", "white", "✗"
    else:
        bg, fg, icon = "#e9ecef", "#6c757d", "○"
    return (
        f'<span style="background:{bg};color:{fg};padding:3px 11px;border-radius:10px;'
        f'font-size:0.82em;font-weight:600;white-space:nowrap;">{icon}&nbsp;{label}</span>'
    )


def _status_pill(label: str) -> str:
    color = STATUS_COLORS.get(label, "#6c757d")
    return (
        f'<span style="background:{color};color:white;padding:3px 11px;border-radius:10px;'
        f'font-size:0.82em;font-weight:600;">{label}</span>'
    )


def build_upload_table(rows: list[dict]) -> str:
    th = "padding:9px 14px;text-align:left;color:#495057;font-weight:600;font-size:0.85em;border-bottom:2px solid #dee2e6;"
    td = "padding:9px 14px;border-bottom:1px solid #f0f0f0;vertical-align:middle;"
    row_html = []
    for r in rows:
        stages = _STAGE_MAP.get(r["status"], _STAGE_MAP["pending"])
        row_html.append(
            f"<tr>"
            f'<td style="{td}font-weight:500;">{r["name"]}</td>'
            f'<td style="{td}color:#6c757d;">{r["size"]}</td>'
            f'<td style="{td}">{_worker_pill("Parse", stages["parse"])}</td>'
            f'<td style="{td}">{_worker_pill("Summarize", stages["summarize"])}</td>'
            f'<td style="{td}">{_worker_pill("Vectorize", stages["vectorize"])}</td>'
            f'<td style="{td}">{_status_pill(r["status"])}</td>'
            f"</tr>"
        )
    return (
        '<table style="width:100%;border-collapse:collapse;font-size:0.9em;">'
        "<thead><tr>"
        f'<th style="{th}">File</th><th style="{th}">Size</th>'
        f'<th style="{th}">Parse</th><th style="{th}">Summarize</th>'
        f'<th style="{th}">Vectorize</th><th style="{th}">Status</th>'
        f"</tr></thead><tbody>{''.join(row_html)}</tbody></table>"
    )


def pipeline_progress(status: str) -> str:
    stages = ["pending","parsing","parsed","summarizing","summarized","vectorizing","vectorized","complete"]
    try:
        idx = stages.index(status)
    except ValueError:
        idx = -1
    parts = []
    for i, stage in enumerate(stages):
        if i < idx:
            parts.append(f"✅ {stage}")
        elif i == idx:
            parts.append(f"🔄 **{stage}**")
        else:
            parts.append(f"⬜ {stage}")
    return " → ".join(parts)


def status_badge(status: str) -> str:
    color = STATUS_COLORS.get(status, "#adb5bd")
    return f'<span style="background:{color};color:white;padding:2px 8px;border-radius:10px;font-size:0.8em;">{status}</span>'

# ---------------------------------------------------------------------------
# Fragment — live document table (auto-refreshes every 2s)
# ---------------------------------------------------------------------------

@st.fragment(run_every=2)
def document_table() -> None:
    try:
        docs = fetch_documents()
    except Exception as e:
        st.warning(f"Database unavailable: {e}")
        return

    st.markdown(f"#### All Documents ({len(docs)} total)")

    if not docs:
        st.info("No documents yet — upload a PDF above.")
        return

    by_status: dict[str, int] = {}
    for d in docs:
        by_status[d.status.value] = by_status.get(d.status.value, 0) + 1

    badge_html = " &nbsp; ".join(
        f'<b>{count}</b> {status_badge(s)}' for s, count in sorted(by_status.items())
    )
    st.markdown(badge_html, unsafe_allow_html=True)
    st.caption(f"Refreshed: {datetime.now(timezone.utc).strftime('%H:%M:%S UTC')}")

    for doc in docs:
        with st.expander(
            f"{doc.original_filename}  —  {doc.status.value}",
            expanded=(doc.status.value in ("failed", "parsing", "summarizing", "vectorizing")),
        ):
            col1, col2 = st.columns([3, 1])
            with col1:
                st.markdown(pipeline_progress(doc.status.value))
            with col2:
                st.write(f"**ID:** `{str(doc.id)[:8]}…`")
                st.write(f"**Pages:** {doc.page_count or '—'}")
                st.write(f"**Chunks:** {doc.chunk_count or '—'}")
                st.write(f"**Created:** {doc.created_at.strftime('%Y-%m-%d %H:%M')}")
            if doc.error_message:
                st.error(f"Error: {doc.error_message}")

# ---------------------------------------------------------------------------
# Page — single scrollable layout, no tabs
# ---------------------------------------------------------------------------

st.markdown(
    '<h2 style="margin-bottom:0;">Papyrus</h2>'
    '<p style="color:#6c757d;margin-top:2px;">Document Processing Pipeline</p>',
    unsafe_allow_html=True,
)
st.divider()

# ── Stream metrics ──────────────────────────────────────────────────────────
try:
    metrics = fetch_stream_metrics()
    cols = st.columns(len(metrics))
    for col, m in zip(cols, metrics):
        with col:
            st.metric(
                label=m["stream"],
                value=f"lag {m['lag']}",
                delta=f"{m['pending']} pending",
                delta_color="inverse",
            )
except Exception as e:
    st.warning(f"Stream metrics unavailable: {e}")

st.divider()

# ── Upload ──────────────────────────────────────────────────────────────────
st.markdown("#### Upload")
st.caption("Parse runs first; Summarize and Vectorize run in parallel after.")

uploaded_files = st.file_uploader(
    label="Choose PDFs",
    type=["pdf"],
    accept_multiple_files=True,
    label_visibility="collapsed",
)

if not uploaded_files:
    st.markdown(
        '<div style="border:2px dashed #ced4da;border-radius:8px;padding:32px;'
        'text-align:center;color:#6c757d;margin:8px 0 16px;">'
        '<div style="font-weight:500;">No files selected</div>'
        '<div style="font-size:0.85rem;margin-top:4px;">Use the file picker above to choose PDFs</div>'
        '</div>',
        unsafe_allow_html=True,
    )
else:
    file_rows = []
    for f in uploaded_files:
        size_kb = len(f.getvalue()) / 1024
        file_rows.append({
            "name": f.name,
            "size": f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb/1024:.1f} MB",
            "status": "pending",
        })

    table_slot = st.empty()
    table_slot.markdown(build_upload_table(file_rows), unsafe_allow_html=True)
    st.markdown("")
    run_btn = st.button("Upload & Process", type="primary")

    if run_btn:
        progress_bar = st.progress(0)

        with st.spinner("Uploading…"):
            try:
                resp = requests.post(
                    f"{settings.api_url}/upload",
                    files=[("files", (f.name, f.getvalue(), "application/pdf")) for f in uploaded_files],
                    timeout=30,
                )
                resp.raise_for_status()
                result = resp.json()
                doc_ids = [d["id"] for d in result["uploaded"]]
            except Exception as e:
                st.error(f"Upload failed: {e}")
                st.stop()

        id_to_row = {did: i for i, did in enumerate(doc_ids)}
        for i, d in enumerate(result["uploaded"]):
            file_rows[i]["status"] = d["status"]

        while True:
            live_docs = fetch_docs_by_ids(doc_ids)
            for did, doc in live_docs.items():
                file_rows[id_to_row[did]]["status"] = doc.status.value

            table_slot.markdown(build_upload_table(file_rows), unsafe_allow_html=True)

            n_done = sum(1 for r in file_rows if r["status"] in TERMINAL)
            progress_bar.progress(int(n_done / len(doc_ids) * 100))

            if n_done == len(doc_ids):
                break
            time.sleep(2)

        n_fail = sum(1 for r in file_rows if r["status"] == "failed")
        if n_fail:
            st.warning(f"{len(doc_ids) - n_fail} completed, {n_fail} failed.")
        else:
            st.success(f"{len(doc_ids)} document(s) processed successfully.")

st.divider()

# ── Live document table ─────────────────────────────────────────────────────
document_table()

st.divider()

# ── Parsed content viewer ───────────────────────────────────────────────────
st.markdown("#### Parsed Content Viewer")

try:
    all_docs = fetch_documents()
    parsed_docs = [d for d in all_docs if d.parsed_key]
except Exception:
    parsed_docs = []

if not parsed_docs:
    st.info("No parsed documents yet.")
else:
    options = {f"{d.original_filename}  ({str(d.id)[:8]}…)": d for d in parsed_docs}
    selected_label = st.selectbox("Select a document", list(options.keys()))
    selected_doc = options[selected_label]

    if st.button("Load Content"):
        with st.spinner("Fetching from MinIO…"):
            try:
                resp = requests.get(
                    f"{settings.api_url}/documents/{selected_doc.id}/parsed",
                    timeout=15,
                )
                resp.raise_for_status()
                content = resp.json()
            except Exception as e:
                st.error(f"Failed to load content: {e}")
                content = None

        if content:
            col1, col2, col3 = st.columns(3)
            col1.metric("Pages", content.get("page_count", "—"))
            col2.metric("Paragraphs", len(content.get("paragraphs", [])))
            col3.metric("Tables", len(content.get("tables", [])))

            st.markdown(f"**Parser:** `{content.get('parser', '—')}`")

            ptab, ttab, itab = st.tabs(["Paragraphs", "Tables", "Images"])

            with ptab:
                paragraphs = content.get("paragraphs", [])
                if paragraphs:
                    search = st.text_input("Filter paragraphs", placeholder="Search…")
                    filtered = [p for p in paragraphs if search.lower() in p.lower()] if search else paragraphs
                    st.caption(f"{len(filtered)} of {len(paragraphs)} paragraphs")
                    for i, para in enumerate(filtered, 1):
                        st.markdown(
                            f'<div style="border-left:3px solid #dee2e6;padding:6px 12px;'
                            f'margin:4px 0;font-size:0.9em;color:#212529;">'
                            f'<span style="color:#adb5bd;font-size:0.8em;">#{i}</span><br>{para}</div>',
                            unsafe_allow_html=True,
                        )
                else:
                    st.info("No paragraphs extracted.")

            with ttab:
                tables = content.get("tables", [])
                if tables:
                    for i, table in enumerate(tables, 1):
                        st.markdown(f"**Table {i}** — page {table.get('page', '?')}")
                        rows = table.get("rows", [])
                        cols = table.get("columns", [])
                        if cols and rows:
                            import pandas as pd
                            st.dataframe(pd.DataFrame(rows, columns=cols), use_container_width=True)
                        elif rows:
                            st.dataframe(pd.DataFrame(rows), use_container_width=True)
                        else:
                            st.caption("Empty table")
                else:
                    st.info("No tables extracted.")

            with itab:
                images = content.get("images", [])
                if images:
                    st.caption(f"{len(images)} image(s) detected")
                    for i, img in enumerate(images, 1):
                        st.markdown(f"**Image {i}** — page {img.get('page', '?')}  |  caption: *{img.get('caption') or 'none'}*")
                else:
                    st.info("No images extracted.")
