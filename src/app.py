import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import logging
import os
import uuid
import warnings

import pandas as pd
import plotly.express as px
import streamlit as st
from pydantic import ValidationError

from src.config import SAMPLES, SUPPORTED_CURRENCIES
from src.extractor import render_document
from src.ingest import Ledger
from src.schemas import ExtractedInvoice, LineItem, ValidationResult

STRETCH = (
    {"width": "stretch"}
    if tuple(map(int, st.__version__.split(".")[:2])) >= (1, 52)
    else {"use_container_width": True}
)
st.set_page_config(page_title="FiscalGuard ZW", page_icon="🛡️", layout="wide")
st.markdown(
    """<style>
.block-container{max-width:1400px;padding-top:3.8rem}
.hero{background:linear-gradient(110deg,#063f37,#086652);color:white;border-radius:20px;padding:24px 30px;margin-bottom:16px}
.hero b{font-size:32px;letter-spacing:-1px}.hero small{letter-spacing:2px;color:#ffdb81;font-weight:700}
.kpi{border:1px solid #8ba69e55;border-radius:16px;padding:16px 18px;min-height:115px;margin-bottom:12px;border-top:4px solid #0a9474}
.kpi b{display:block;font-size:1.55rem;line-height:1.3}.kpi span{font-size:.86rem;font-weight:600}
.gold{border-top-color:#eca931}.pill{display:inline-block;border-radius:20px;padding:5px 14px;background:#dcfce7;color:#065f46;font-size:14px;font-weight:700}
.warn{background:#fff1c5;color:#78350f}
[data-testid=stTabs] button p{font-weight:600}
</style>
<div class="hero"><small>ZW &nbsp; / &nbsp; SUPPLIER CONTROLS</small><br><b>FiscalGuard ZW</b><br>Check fiscal details and VAT before posting supplier invoices.</div>""",
    unsafe_allow_html=True,
)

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
risk = [
    f"{c} {sum(invoices[i].vat_amount for i in queue if invoices[i].currency == c):,.2f}"
    for c in SUPPORTED_CURRENCIES
]
metrics = [
    ("Total Invoices Audited", len(rows)),
    ("Auto-Approved (VAT Protected)", sum(r["state"] == "APPROVED" for r in rows)),
    ("Flagged Exceptions", len(queue)),
    ("Total Input VAT at Risk", "<br>".join(risk)),
]
for idx, (col, (label, value)) in enumerate(zip(st.columns(4), metrics)):
    col.markdown(
        f'<div class="kpi {"gold" if idx > 1 else ""}"><span>{label}</span><b>{value}</b></div>',
        unsafe_allow_html=True,
    )
st.caption(
    "Local checks only • No live ZIMRA verification • Risk includes open exceptions in supported currencies only."
)
if "flash" in session:
    st.info(session.pop("flash"))


def audit(name: str, data: bytes, provider: str = "Offline") -> None:
    try:
        with (
            st.spinner("Reading the document and checking VAT…"),
            warnings.catch_warnings(record=True) as notices,
        ):
            session.selected, duplicate = ledger.audit(name, data, provider)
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
        logging.getLogger(__name__).warning(
            "Invoice audit failed (%s)", type(error).__name__
        )
        st.error(
            "Could not read this invoice. Use a single unlocked PDF page or PNG/JPG up to 12 MiB. For provider errors, check credentials or retry offline."
        )
        return
    st.rerun()


def preview(id: int) -> None:
    inv = invoices[id]
    st.markdown(
        '<span class="pill">✓ QR decoded</span>'
        if inv.qr_payload_raw
        else '<span class="pill warn">No readable QR</span>',
        unsafe_allow_html=True,
    )
    st.image(render_document(ledger.source(id)), **STRETCH)
    if inv.qr_payload_raw:
        with st.expander("Decoded payload"):
            st.code(inv.qr_payload_raw, language=None)


def notes(id: int) -> None:
    row = records[id]
    inv = invoices[id]
    st.subheader(inv.supplier_name or "Unknown supplier")
    st.text(
        f"{inv.invoice_number}  ·  {inv.invoice_date}  ·  Confidence {inv.confidence_score:.0%}"
    )
    if row["state"] == "FLAGGED":
        st.error("🚨 Un-fiscalised / Math Error or review required")
    elif row["state"] == "REJECTED":
        st.error("Supplier invoice rejected")
    else:
        st.success("✅ FDMS Verified locally · " + row["state"].replace("_", " "))
    result = ValidationResult.model_validate_json(row["validation"])
    for reason in result.failure_reasons:
        st.warning(reason)


def review(id: int, edited: ExtractedInvoice | None) -> None:
    try:
        state = ledger.review(id, records[id]["revision"], edited)
    except ValueError as e:
        st.error(str(e))
        return
    session.flash = "Review saved • " + state.replace("_", " ")
    st.rerun()


live, review_tab, export = st.tabs(
    [
        "Live Audit & Upload",
        f"Exception Queue ({len(queue)})",
        "Audit-Ready Ledger & Export",
    ]
)
with live:
    left, right = st.columns(2, gap="large")
    with left:
        st.subheader("Upload a supplier invoice")
        st.caption(
            "Use fictional data in public demos. Source documents are retained in SQLite."
        )
        file = st.file_uploader(
            "Single page • 12 MiB maximum", type=["pdf", "png", "jpg", "jpeg"]
        )
        options = ["Offline"] + [
            name
            for name, key in [
                ("Gemini", "GEMINI_API_KEY"),
                ("OpenAI", "OPENAI_API_KEY"),
            ]
            if os.getenv(key)
        ]
        provider = st.selectbox("Extraction mode", options)
        st.caption(
            "Offline OCR requires human review for non-samples."
            if provider == "Offline"
            else f"Auditing sends the rendered invoice to {provider}."
        )
        if st.button("Audit invoice", type="primary", disabled=file is None):
            audit(file.name, file.getvalue(), provider)
    with right:
        st.subheader("Try Sample Zimbabwean Invoices")
        st.caption("Expo demo • Fictional transactions with scannable QR codes")
        samples = sorted(p for p in SAMPLES.iterdir() if p.suffix in {".pdf", ".png"})
        for filename, label in [
            ("01-USD-valid.pdf", "✓  Harare Hardware   ·   USD"),
            ("07-USD-vat-error.pdf", "⚠  VAT error   ·   USD"),
            ("09-USD-missing-device.pdf", "⚠  Missing device   ·   USD"),
        ]:
            if st.button(label, **STRETCH):
                audit(filename, (SAMPLES / filename).read_bytes())
        choice = st.selectbox(
            "All 12 examples",
            samples,
            format_func=lambda p: p.name,
            index=None,
            placeholder="Choose a receipt to audit",
        )
        if choice and choice.name != session.get("last_sample"):
            session.last_sample = choice.name
            audit(choice.name, choice.read_bytes())
        if not choice:
            session.last_sample = None
    if session.get("selected") in records:
        id = session.selected
        inv = invoices[id]
        st.divider()
        left, right = st.columns([4, 5], gap="large")
        with left:
            preview(id)
        with right:
            notes(id)
            st.dataframe(
                [x.model_dump() for x in inv.line_items],
                hide_index=True,
                **STRETCH,
            )
            st.text(f"Subtotal {inv.subtotal:,.2f}   •   VAT {inv.vat_amount:,.2f}")
            st.metric("Invoice total", f"{inv.currency} {inv.total_amount:,.2f}")
            with st.expander("Fiscal details"):
                st.json(inv.model_dump(exclude={"qr_payload_raw", "line_items"}))
with review_tab:
    if not queue:
        st.success("No invoices waiting for review.")
    else:
        id = st.selectbox(
            "Review a flagged document",
            queue,
            format_func=lambda i: f"#{i}  {records[i]['filename']}",
        )
        inv = invoices[id]
        left, right = st.columns([4, 5], gap="large")
        with left:
            preview(id)
        with right:
            notes(id)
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
with export:
    search = st.text_input("Search by supplier, invoice, TIN or filename")
    currency = st.selectbox("Currency", ["All"] + SUPPORTED_CURRENCIES)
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
                (df.source != "Demo") & df.state.isin(["APPROVED", "MANUALLY_APPROVED"])
            ]
        chart = df[df.state != "REJECTED"].copy()
        if not chart.empty:
            chart["category"] = chart.state.map(
                lambda s: "At risk" if s == "FLAGGED" else "Approved"
            )
            grouped = chart.groupby(
                ["currency", "category"], as_index=False
            ).vat_amount.sum()
            st.plotly_chart(
                px.bar(
                    grouped,
                    x="currency",
                    y="vat_amount",
                    color="category",
                    barmode="group",
                    color_discrete_map={"Approved": "#008562", "At risk": "#e5a229"},
                    labels={
                        "vat_amount": "Input VAT",
                        "currency": "Currency",
                        "category": "Status",
                    },
                    height=310,
                ),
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
        st.caption(
            "Use Posting only to exclude demo, rejected and flagged rows. Check the destination template before importing."
        )
        st.download_button(
            "Download ZIMRA / Pastel-Ready CSV",
            safe.to_csv(index=False).encode("utf-8-sig"),
            "fiscalguard.csv",
            "text/csv",
        )
    else:
        st.info("No matching invoices yet.")
