import base64
from html import escape
from pathlib import Path

import streamlit as st

from src.config import STANDARD_VAT_RATE, SUPPORTED_CURRENCIES
from src.schemas import ValidationResult

HERE = Path(__file__).parent


def html(body: str):
    st.markdown(body, unsafe_allow_html=True)


def theme():
    css = (HERE / "style.css").read_text()
    for family in ["Plus Jakarta Sans", "JetBrains Mono"]:
        data = base64.b64encode(
            (HERE / (family.lower().replace(" ", "-") + ".woff2")).read_bytes()
        ).decode()
        css += f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,{data});font-weight:100 800;font-display:swap}}'

    art = base64.b64encode((HERE / "facade.svg").read_bytes()).decode()
    html(
        f"<style>{css}.mast{{background-image:url(data:image/svg+xml;base64,{art})}}</style>"
    )


def header(section: str, number: int, summary: str):
    html(
        f"""<div class="mast"><div class="mast-title">FISCALGUARD</div><div class="scope">
    <div><b>{STANDARD_VAT_RATE:.0%}</b>ZIMRA VAT AUDIT</div>
    <div><b>{len(SUPPORTED_CURRENCIES):02}</b>CURRENCIES · USD / ZIG</div>
    <div><b>24/7</b>FDMS RECONCILIATION</div></div></div>
    <div class="chapter"><div><div class="hint">0{number} &nbsp; / &nbsp; {section.upper()}</div><div class="display">{["Audit a supplier invoice", "Review exceptions", "Treasury ledger"][number - 1]}</div></div><div class="intro">{summary}</div></div>""".replace(
            "\n    ", ""
        )
    )


def heading(title: str, badge: str = "") -> None:
    html(f'<div class="row"><div class="title">{escape(title)}</div>{badge}</div>')


def empty():
    html(
        """<div class="empty"><div class="folio"><div class="paper"><b>FG &nbsp; / &nbsp; ZW</b><hr><div class="strokes"></div><div class="stamp">ZW</div></div></div><div class="hint">Dossier &nbsp; / &nbsp; 00</div><strong>Awaiting an invoice</strong><div class="sub">Your receipt, fiscal identifiers and VAT checks will appear here after an audit.</div></div>"""
    )


def rules(row, failures_only=False):
    groups = {
        "FDMS identifiers": [],
        "Supplier & invoice": [],
        "Currency": [],
        "Line items & VAT": [],
        "Extraction confidence": [],
    }
    for reason in ValidationResult.model_validate_json(
        row["validation"]
    ).failure_reasons:
        if "mismatch" in reason or "line items" in reason:
            group, code = "Line items & VAT", "MATH_MISMATCH"
        elif "confidence" in reason:
            group, code = "Extraction confidence", "LOW_CONFIDENCE"
        elif "currency" in reason:
            group, code = "Currency", "UNSUPPORTED_CURRENCY"
        elif "invoice" in reason:
            group, code = "Supplier & invoice", "INVOICE_DETAILS"
        else:
            group, code = (
                "FDMS identifiers",
                "MISSING_FDMS_CODE"
                if "verification code" in reason
                else "INVALID_FDMS_FIELD",
            )
        groups[group].append(f'<span class="mono">{code}</span> · {escape(reason)}')
    for n, (label, errors) in enumerate(groups.items()):
        if errors or not failures_only:
            text = "<br>".join(errors) if errors else "✓ &nbsp;" + label
            html(
                f'<div class="rule {"bad" if errors else "good"}" style="animation-delay:{60 * n}ms">{text}</div>'
            )


def details(inv):
    html(
        f'<div class="mono">{escape(inv.invoice_number)} · {escape(inv.invoice_date)} · {inv.confidence_score:.0%} confidence</div>'
    )
    cells = "".join(
        f"<tr><td>{escape(x.description)} · {x.tax}</td><td>{x.quantity:g}</td><td>{x.unit_price:,.2f}</td><td>{x.total:,.2f}</td></tr>"
        for x in inv.line_items
    )
    html(
        f'<table class="lines"><tr><th>Item</th><th>Qty</th><th>Unit</th><th>Net</th></tr>{cells}</table><div class="mono">Net {inv.subtotal:,.2f} · VAT {inv.vat_amount:,.2f} · Total {escape(inv.currency)} {inv.total_amount:,.2f}</div>'
    )
    with st.expander("Fiscal identifiers"):
        for key in (
            "supplier_tin",
            "device_id",
            "fiscal_day",
            "receipt_counter",
            "verification_code",
        ):
            html(
                f'<div class="row"><span class="hint">{key.replace("_", " ").upper()}</span><span class="mono">{escape(str(getattr(inv, key) or "—"))}</span></div>'
            )


def highlight_qr(image, payload: str) -> None:
    """Outline the matching symbol on the disposable preview only."""
    from PIL import ImageDraw

    try:
        from pyzbar.pyzbar import ZBarSymbol, decode

        symbols = decode(image, symbols=[ZBarSymbol.QRCODE])
    except (ImportError, OSError):
        return
    for symbol in symbols:
        if symbol.data.decode("utf8", "replace") == payload:
            x, y, w, h = symbol.rect
            pad = max(4, w // 30)
            ImageDraw.Draw(image).rounded_rectangle(
                (x - pad, y - pad, x + w + pad, y + h + pad),
                radius=pad,
                outline="#8C7A6B",
                width=max(2, pad // 3),
            )
            break
