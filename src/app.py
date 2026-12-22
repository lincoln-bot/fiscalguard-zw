import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import base64
import logging
import os
import sqlite3
import uuid
import warnings
from time import perf_counter

import pandas as pd
import plotly.express as px
import streamlit as st
from PIL import ImageEnhance, ImageOps
from pydantic import ValidationError

from src.config import SAMPLES, SUPPORTED_CURRENCIES
from src.errors import InvalidDocument
from src.extractor import render_document
from src.ingest import Ledger
from src.schemas import ExtractedInvoice, LineItem, ValidationResult
from src.ui.views import (
    details,
    empty,
    header,
    heading,
    highlight_qr,
    html,
    rules,
)

st.set_page_config(page_title="FiscalGuard ZW", page_icon="🛡️", layout="wide")
STRETCH = {"width": "stretch"}
session = st.session_state
if "workspace" not in session:
    session.workspace = uuid.uuid4().hex
ledger = Ledger(
    os.getenv("FISCALGUARD_DB", "fiscalguard.db"),
    os.getenv("FISCALGUARD_WORKSPACE") or session.workspace,
)
rows = ledger.rows()
records = {r["id"]: r for r in rows}
invoices = {
    i: ExtractedInvoice.model_validate_json(r["extracted"]) for i, r in records.items()
}
queue = [i for i, r in records.items() if r["state"] == "FLAGGED"]
times = session.setdefault("audit_times", [])


@st.cache_data(show_spinner=False)
def hero_background(filename: str, modified_ns: int) -> str:
    """Use primitive cache keys and invalidate on file changes."""
    path = Path(filename)
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def theme() -> None:
    """Keep startup helpers together across Streamlit script reloads."""
    ui = Path(__file__).parent / "ui"
    css = (ui / "style.css").read_text()
    for family in ["Plus Jakarta Sans", "JetBrains Mono"]:
        data = base64.b64encode(
            (ui / (family.lower().replace(" ", "-") + ".woff2")).read_bytes()
        ).decode()
        css += f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,{data});font-weight:100 800;font-display:swap}}'

    for name in ("hero_bg.png", "hero_bg.jpg"):
        hero = Path(ROOT) / "assets" / name
        try:
            image = hero_background(str(hero), hero.stat().st_mtime_ns)
        except OSError:
            continue
        css += f".stApp::before{{background-image:url({image})}}"
        break
    else:
        logging.getLogger(__name__).warning(
            "No readable hero image. Using the base theme."
        )
    html(f"<style>{css}</style>")


theme()
if "flash" in session:
    st.toast(session.pop("flash"))


def clear_failure() -> None:
    session.pop("upload_failure", None)


def audit_error(error: Exception, provider: str) -> str:
    if isinstance(error, InvalidDocument):
        label = "Invalid File Format"
    elif isinstance(error, sqlite3.Error):
        label = "Ledger error"
    elif isinstance(error, ValidationError):
        issue = error.errors(include_input=False)[0]
        field = ".".join(map(str, issue["loc"])) or "invoice"
        return f"{provider} validation error: {field} — {issue['msg'][:150]}"
    elif provider != "Offline":
        label = f"{provider} API Error"
    else:
        label = "Offline audit error"
    reason = getattr(error, "message", None) or str(error) or type(error).__name__
    for name in ("GEMINI_API_KEY", "OPENAI_API_KEY"):
        if key := os.getenv(name):
            reason = reason.replace(key, "[redacted]")
    return f"{label}: {' '.join(reason.split())[:200]}"


def audit(name: str, data: bytes, provider: str = "Offline") -> None:
    clear_failure()
    overlay = st.empty()
    overlay.markdown(
        '<div class="scan">Checking invoice</div>',
        unsafe_allow_html=True,
    )
    start = perf_counter()
    try:
        with warnings.catch_warnings(record=True) as notices:
            session.selected, duplicate = ledger.audit(name, data, provider)
        if not duplicate:
            times.append(perf_counter() - start)
        session.flash = (
            (
                "Duplicate skipped. Showing the existing record."
                if duplicate
                else "Audit recorded."
            )
            + " "
            + " ".join(
                str(n.message)
                for n in notices
                if n.category == RuntimeWarning
                and str(n.message).startswith(("ZBar", "OCR"))
            )
        )
    except Exception as error:  # noqa: BLE001 - SDK and document parser boundary
        logging.getLogger(__name__).exception("Invoice audit failed using %s", provider)
        message = audit_error(error, provider)
        if provider == "Offline":
            st.error(message)
        else:
            session.upload_failure = message
        return
    finally:
        overlay.empty()
    st.rerun()


def preview(id: int):
    qr = invoices[id].qr_payload_raw
    html(
        '<span class="tag good">✓ QR decoded</span>'
        if qr
        else '<span class="tag bad">QR unreadable</span>'
    )
    image = render_document(ledger.source(id))
    zoom = st.slider("Receipt zoom", 100, 300, 100, 25, key=f"zoom{id}")
    if st.toggle("Enhance clarity", key=f"clarity{id}"):
        image = ImageEnhance.Sharpness(ImageOps.autocontrast(image)).enhance(2)
    if qr and st.toggle("Highlight QR", value=True, key=f"highlight{id}"):
        highlight_qr(image, qr)
    if zoom > 100:
        x = st.slider("Horizontal position", 0, 100, 50)
        y = st.slider("Vertical position", 0, 100, 50)
        w, h = image.width * 100 // zoom, image.height * 100 // zoom
        l, t = (image.width - w) * x // 100, (image.height - h) * y // 100
        image = image.crop((l, t, l + w, t + h))
    st.image(
        ImageOps.colorize(ImageOps.grayscale(image), "#261E19", "#FCFBF7"),
        width="stretch",
        caption=f"Receipt · {invoices[id].invoice_number} · {invoices[id].currency} {invoices[id].total_amount:,.2f} · {records[id]['state']}",
    )
    if qr:
        with st.expander("Decoded QR payload"):
            st.code(qr, language=None)


def review(id: int, edited: ExtractedInvoice | None) -> None:
    try:
        state = ledger.review(id, records[id]["revision"], edited)
    except ValueError as e:
        st.error(str(e))
        return

    session.flash = "Review saved · " + state.replace("_", " ")
    st.rerun()


def queue_sample() -> None:
    # Clear the picker so a later rerun cannot resubmit the same sample.
    session.pending_sample = session.sample_picker
    session.sample_picker = None


studio, triage, analytics = "Audit Studio", "Exception Triage", "Treasury Ledger"
with st.container(key="scenery"):
    with st.container(key="nav"):
        brand, nav, pilot = st.columns([2, 6, 2], vertical_alignment="center")
        with brand:
            html('<div class="brand">FISCALGUARD ZW</div>')
        with pilot:
            html('<span class="pilot">Pilot prototype</span>')
        tab = nav.radio(
            "Workspace",
            [studio, triage, analytics],
            horizontal=True,
            label_visibility="collapsed",
            key="workspace_nav",
            width="stretch",
        )
    if tab == studio:
        header(
            "Live invoice studio",
            1,
            "Check supplier details, fiscal codes and VAT before posting. Upload one invoice or explore a Zimbabwean sample.",
        )
    elif tab == triage:
        header(
            "Exception triage",
            2,
            f"{len(queue)} awaiting review. Compare each flagged field with the source receipt before approving or rejecting the invoice.",
        )
    else:
        header(
            "Treasury ledger & export",
            3,
            "Review VAT exposure by currency and export approved transactions for your accounting records.",
        )
if tab == studio:
    left, right = st.columns([5, 7], gap="medium")
    with left, st.container(key="panelUpload"):
        heading("Invoice scanner", badge='<span class="tag">PDF · PNG · JPG · HEIC</span>')
        file = st.file_uploader(
            "Upload an invoice",
            type=["pdf", "png", "jpg", "jpeg", "heic", "heif"],
            on_change=clear_failure,
            label_visibility="collapsed",
        )
        options = ["Offline"] + [
            name
            for name, key in [
                ("Gemini", "GEMINI_API_KEY"),
                ("OpenAI", "OPENAI_API_KEY"),
            ]
            if os.getenv(key)
        ]
        provider = (
            st.selectbox("Extraction mode", options, on_change=clear_failure)
            if len(options) > 1
            else "Offline"
        )
        if provider != "Offline":
            st.caption(f"Rendered page shared with {provider} for extraction.")
        if st.button(
            "Audit invoice", type="primary", disabled=file is None, width="stretch"
        ):
            audit(file.name, file.getvalue(), provider)
        if file is not None and "upload_failure" in session:
            st.error(session.upload_failure)
            if st.button("Retry Using Offline Fallback", width="stretch"):
                audit(file.name, file.getvalue(), "Offline")
        samples = {
            "Hardware · USD": "01-USD-valid.pdf",
            "Pharmacy · ZiG": "02-ZiG-exempt.png",
            "Telecom · USD": "03-USD-valid.pdf",
            "Fuel · ZiG": "04-ZiG-valid.png",
            "Zero-rated goods · USD": "05-USD-zero.pdf",
            "Stationery · ZiG": "06-ZiG-valid.png",
            "VAT discrepancy · USD": "07-USD-vat-error.pdf",
            "Total mismatch · ZiG": "08-ZiG-total-error.png",
            "Missing device · USD": "09-USD-missing-device.pdf",
            "Missing code · ZiG": "10-ZiG-missing-code.png",
            "Subtotal mismatch · USD": "11-USD-subtotal-error.pdf",
            "Blurry receipt · ZiG": "12-ZiG-blurry.png",
        }
        st.selectbox(
            "Sample invoices",
            list(samples),
            index=None,
            placeholder="Choose a sample invoice (12)",
            label_visibility="collapsed",
            key="sample_picker",
            on_change=queue_sample,
        )
        selected = session.pop("pending_sample", None)
        with st.container(key="quickTests", horizontal=True, gap="xsmall"):
            for label, example in (
                ("Valid USD", "Hardware · USD"),
                ("VAT Discrepancy", "VAT discrepancy · USD"),
                ("Un-fiscalised", "Missing device · USD"),
            ):
                if st.button(label):
                    selected = example
        if selected:
            path = SAMPLES / samples[selected]
            audit(path.name, path.read_bytes())
        st.caption(
            "Samples run offline. Upload one page up to 12 MiB. Originals are stored in SQLite."
        )
    with right, st.container(key="panelPassport"):
        id = session.get("selected")
        if id not in records:
            heading("ZIMRA Compliance Dossier")
            empty()
        else:
            row = records[id]
            inv = invoices[id]
            tone = "bad" if row["state"] in ("FLAGGED", "REJECTED") else "good"
            heading(
                "ZIMRA Compliance Dossier",
                f'<span class="tag {tone}">{row["state"].replace("_", " ")}</span>',
            )
            heading(inv.supplier_name or "Unknown supplier")
            details(inv)
            rules(row)
            with st.expander(
                "Receipt & QR · "
                + ("Decoded" if inv.qr_payload_raw else "Unavailable"),
                expanded=True,
            ):
                preview(id)
elif tab == triage:
    with st.container(key="panelQueue"):
        if not queue:
            html('<div class="rule good">No invoices waiting for review.</div>')
        else:
            id = st.selectbox(
                "Review a flagged document",
                queue,
                format_func=lambda i: f"#{i}  {records[i]['filename']}",
            )
    if queue:
        inv = invoices[id]
        left, right = st.columns([4, 5], gap="large")
        with left, st.container(key="panelReceipt"):
            preview(id)
        with right, st.container(key="panelReview"):
            rules(records[id], True)
            key = f"{id}-{records[id]['revision']}"
            with st.form("review-" + key):
                fields = inv.model_dump()
                cols = st.columns(2)
                for j, k in enumerate(
                    [
                        "supplier_name",
                        "invoice_number",
                        "invoice_date",
                        "currency",
                        "supplier_tin",
                        "device_id",
                        "fiscal_day",
                        "receipt_counter",
                        "verification_code",
                        "subtotal",
                        "vat_amount",
                        "total_amount",
                    ]
                ):
                    value = fields[k]
                    label = k.replace("_", " ").title()
                    col = cols[j % 2]
                    if k in ("fiscal_day", "receipt_counter"):
                        fields[k] = col.number_input(
                            label, value=value or 0, step=1, key=key + k
                        )
                    elif isinstance(value, float):
                        fields[k] = col.number_input(
                            label, min_value=0.0, value=value, step=0.01, key=key + k
                        )
                    else:
                        fields[k] = col.text_input(
                            label, value=value or "", key=key + k
                        )
                st.caption("Net items • Tax must be standard, zero or exempt")
                frame = pd.DataFrame(
                    fields["line_items"], columns=list(LineItem.model_fields)
                ).astype({"quantity": float, "unit_price": float, "total": float})
                items = st.data_editor(
                    frame, num_rows="dynamic", key=key + "items", hide_index=True
                )
                confirmed = st.checkbox(
                    "I checked all values against the source and confirm the transcription.",
                    key=key + "checked",
                )
                submit = st.form_submit_button("Approve & Re-Validate", type="primary")
                reject = st.form_submit_button("Reject Supplier Invoice")
            if reject:
                review(id, None)
            if submit:
                fields["line_items"] = items.to_dict("records")
                if confirmed:
                    fields["confidence_score"] = 1.0
                try:
                    review(id, ExtractedInvoice.model_validate(fields))
                except ValidationError:
                    st.error(
                        "Complete each item and check numeric fields and tax categories."
                    )
else:
    with st.container(key="panelLedger"):
        search = st.text_input("Search by supplier, invoice, TIN or filename")
        currency = st.radio("Currency", ["All"] + SUPPORTED_CURRENCIES, horizontal=True)
        data = []
        for i, r in records.items():
            inv = invoices[i]
            if currency != "All" and inv.currency != currency:
                continue
            if (
                search.casefold()
                not in " ".join(
                    [
                        inv.supplier_name,
                        inv.invoice_number,
                        inv.supplier_tin or "",
                        r["filename"],
                    ]
                ).casefold()
            ):
                continue
            data.append(
                {
                    "state": r["state"],
                    "source": r["provider"],
                    **inv.model_dump(exclude={"line_items", "qr_payload_raw"}),
                    "file": r["filename"],
                    "audited_utc": r["created_at"],
                    "updated_utc": r["updated_at"],
                    "notes": " | ".join(
                        ValidationResult.model_validate_json(
                            r["validation"]
                        ).failure_reasons
                    ),
                    "sha256": r["digest"],
                }
            )
        if data:
            df = pd.DataFrame(data)
            for field in ("fiscal_day", "receipt_counter"):
                df[field] = df[field].astype("Int64")
            if st.checkbox("Posting only · approved non-demo invoices"):
                df = df[
                    (df.source != "Demo")
                    & df.state.isin(["APPROVED", "MANUALLY_APPROVED"])
                ]
            chart = df[df.state != "REJECTED"].copy()
            if not chart.empty:
                chart["category"] = chart.state.map(
                    lambda s: "At risk" if s == "FLAGGED" else "Approved"
                )
                grouped = chart.groupby(
                    ["currency", "category"], as_index=False
                ).vat_amount.sum()
                bars, donut = st.columns([3, 2])
                donut.plotly_chart(
                    px.pie(
                        chart,
                        names="category",
                        hole=0.7,
                        color="category",
                        color_discrete_map={
                            "Approved": "#261E19",
                            "At risk": "#B49A7F",
                        },
                        height=310,
                    ).update_layout(
                        title="Invoice mix",
                        font_family="Plus Jakarta Sans",
                        font_color="#261E19",
                        paper_bgcolor="rgba(0,0,0,0)",
                        margin={"t": 50, "b": 30, "l": 10, "r": 10},
                        legend_orientation="h",
                    ),
                    theme=None,
                    width="stretch",
                )
                bars.plotly_chart(
                    px.bar(
                        grouped,
                        x="currency",
                        y="vat_amount",
                        color="category",
                        barmode="group",
                        color_discrete_map={
                            "Approved": "#261E19",
                            "At risk": "#B49A7F",
                        },
                        labels={
                            "vat_amount": "Input VAT",
                            "currency": "Currency",
                            "category": "Status",
                        },
                        height=310,
                    )
                    .update_layout(
                        font_family="Plus Jakarta Sans",
                        font_color="#261E19",
                        paper_bgcolor="rgba(0,0,0,0)",
                        plot_bgcolor="rgba(0,0,0,0)",
                        margin={"t": 20, "b": 20},
                        bargap=0.6,
                    )
                    .update_yaxes(
                        gridcolor="#DFD7C8", tickfont_family="JetBrains Mono"
                    ),
                    theme=None,
                    **STRETCH,
                )
            st.dataframe(df, hide_index=True, **STRETCH)
            safe = df.apply(
                lambda col: col.map(
                    lambda x: (
                        "'" + x
                        if isinstance(x, str)
                        and x.lstrip().startswith(("=", "+", "-", "@"))
                        else x
                    )
                )
            )
            with st.container(
                key="panelExport", horizontal=True, vertical_alignment="center"
            ):
                st.caption(
                    "Use Posting only to exclude demo, rejected and flagged rows. Check the destination template before importing."
                )
                st.download_button(
                    "Download Pastel / QuickBooks CSV",
                    safe.to_csv(index=False).encode("utf-8-sig"),
                    "fiscalguard.csv",
                    "text/csv",
                )
        else:
            html('<div class="rule good">No matching invoices yet.</div>')
st.caption(
    f"{len(rows)} audited · {len(queue)} open · "
    + (f"{sum(times) / len(times):.2f} s average this session · " if times else "")
    + "Local screening only · No live ZIMRA verification."
)
