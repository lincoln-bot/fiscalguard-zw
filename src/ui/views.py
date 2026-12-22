import base64
from html import escape
from pathlib import Path
from statistics import mean

import streamlit as st

from src.config import SUPPORTED_CURRENCIES
from src.schemas import ValidationResult

HERE = Path(__file__).parent


def html(body: str):
    st.markdown(body, unsafe_allow_html=True)


def icon(path: str) -> str:
    return f'<svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>'


DOC = "M5 2h10l4 4v16H5z M14 2v6h5 M9 12h6 M9 16h4"
SHIELD = "M12 2l9 4v6q-1 7-9 10-8-3-9-10V6z M8 12l3 3 5-6"


def header(rows, invoices, times):
    css = (HERE / "style.css").read_text()
    for family in ["Plus Jakarta Sans", "JetBrains Mono"]:
        data = base64.b64encode(
            (HERE / (family.lower().replace(" ", "-") + ".woff2")).read_bytes()
        ).decode()
        css += f'@font-face{{font-family:"{family}";src:url(data:font/woff2;base64,{data});font-weight:100 800;font-display:swap}}'
    html(f"<style>{css}</style>")
    html(
        """<div class="bar"><div class="brand"><svg width="37" height="41" viewBox="0 0 40 44"><path fill="#103b34" d="M20 1L38 8V22Q36 36 20 43Q4 36 2 22V8Z"/><path fill="#f6b443" d="M10 13L29 8V14L16 18V21L26 18V24L16 27V34L10 28Z"/></svg>FiscalGuard <span>ZW</span></div><div class="row"><span class="tag good"><i class="pulse"></i> FDMS Engine Active · Pilot Environment</span><span class="hint">Pilot Prototype — Session storage resets on reboot</span></div></div>"""
    )
    approved = [
        invoices[r["id"]]
        for r in rows
        if r["state"] in ("APPROVED", "MANUALLY_APPROVED")
    ]
    caught = sum(r["state"] != "APPROVED" for r in rows)
    count = len(rows)
    money = "<br>".join(
        f"{c} {sum(i.vat_amount for i in approved if i.currency == c):,.2f}"
        for c in SUPPORTED_CURRENCIES
    )
    metrics = [
        ("Invoices Audited", count, DOC, "#365f99", "#ecf3ff", count),
        ("VAT Protected", money, SHIELD, "#078362", "#def7ec", len(approved)),
        (
            "Exceptions Caught",
            caught,
            "M12 3L2 21H22Z M12 10v4 M12 17v.1",
            "#ce3545",
            "#ffeded",
            caught,
        ),
        (
            "Avg Audit Latency",
            f"{mean(times):.2f} s" if times else "—",
            "M12 7v6l4 2 M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0",
            "#ba6907",
            "#fff3d9",
            len(times),
        ),
    ]
    cards = ""
    for n, (title, val, path, color, bg, num) in enumerate(metrics):
        cards += f'<div class="stat" style="--delay:{n * 60}ms;--tone:{color};--tint:{bg}"><label>{title}<i>{icon(path)}</i></label><strong class="{"money" if n == 1 else ""}">{val}</strong><div class="track" title="{num} of {count} invoices"><div style="width:{100 * num / max(count, 1)}%"></div></div></div>'
    html(f'<div class="stats">{cards}</div>')


def heading(title, passport=False, badge=""):
    html(
        f'<div class="row"><div class="title">{icon(SHIELD if passport else DOC)}{escape(title)}</div>{badge}</div>'
    )


def empty():
    html(
        """<div class="empty"><svg viewBox="0 0 320 220" aria-hidden="true"><circle cx="160" cy="110" r="103" fill="#cfebe1"/><circle cx="160" cy="110" r="88" stroke="#96cbb8" stroke-dasharray="3 6" fill="none"/><g transform="rotate(-10 156 110)"><rect x="96" y="22" width="132" height="174" rx="11" fill="#85bfad"/><rect x="90" y="16" width="132" height="174" rx="11" fill="white" stroke="#aecfc5"/><path stroke="#173d35" stroke-width="6" d="M108 40h56"/><path stroke="#c9dcd7" stroke-width="5" d="M108 54h82M108 82h35m28 0h28M108 96h30m32 0h29M108 110h44m17 0h30"/><path stroke="#e69814" stroke-width="4" d="M108 68h93"/><path fill="none" stroke="#264c46" stroke-width="4" d="M109 132h10v10h-10zM127 132h10v10h-10zM109 150h10v10h-10zM126 148v8h10v6m-2-14h5"/></g><path d="M211 103l40 15v30q-3 29-40 46-37-17-40-46v-30z" fill="#075443" stroke="#fff" stroke-width="5"/><path d="M194 147l12 12 23-27" stroke="#ffc058" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" fill="none"/><path stroke="#009473" stroke-width="3" fill="none" stroke-linecap="round" d="M52 70V48h22 M247 48h22v22 M52 152v22h22 M269 152v22h-15"/></svg><b>Ready for your first scan</b><div class="sub">Upload an invoice or select a sample to see its receipt, fiscal details and VAT checks here.</div></div>"""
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
                outline="#10B981",
                width=max(2, pad // 3),
            )
            break
