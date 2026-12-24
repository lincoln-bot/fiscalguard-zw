"""Generate deterministic fictional invoices with printed buyer details."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import io
import json
from datetime import date

import pdfplumber
import qrcode
from PIL import ImageFilter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from src.config import DATA, SAMPLES, vat_rate
from src.schemas import ExtractedInvoice, LineItem

CASES = [
    ("Harare Hardware", "Cement bag", 12, "USD", "valid"),
    ("Bulawayo Pharmacy", "Prescription pack", 180, "ZiG", "exempt"),
    ("Mutare Telecom", "Fibre installation", 68, "USD", "valid"),
    ("Gweru Fuels", "Diesel voucher", 420, "ZiG", "valid"),
    ("Masvingo Foods", "Maize meal", 15, "USD", "zero"),
    ("Kwekwe Stationery", "A4 paper carton", 250, "ZiG", "valid"),
    ("Chitungwiza Tools", "Drill bit set", 24, "USD", "vat-error"),
    ("Kariba Office", "Printer ink", 350, "ZiG", "total-error"),
    ("Bindura Timber", "Pine board", 16, "USD", "missing-device"),
    ("Kadoma Textiles", "Cotton roll", 540, "ZiG", "missing-code"),
    ("Marondera Supply", "Seed tray", 8, "USD", "subtotal-error"),
    ("Chinhoyi Print", "Poster pack", 125, "ZiG", "blurry"),
]


def render(inv: ExtractedInvoice, path: Path) -> None:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(420, 636), invariant=1)
    c.setFillColor("#073e36")
    c.rect(0, 550, 420, 86, fill=1, stroke=0)
    c.setFillColor("white")
    c.setFont("Helvetica-Bold", 19)
    c.drawString(24, 598, inv.supplier_name)
    c.setFont("Helvetica", 10)
    c.drawString(
        24, 572, f"TAX INVOICE    /    {inv.invoice_number}    /    {inv.invoice_date}"
    )
    c.drawRightString(396, 598, "SAMPLE   |   ZW")
    c.setFillColor("#18323d")
    c.drawString(24, 526, f"Supplier TIN: {inv.supplier_tin}")
    c.drawRightString(396, 526, f"Currency: {inv.currency}")
    c.drawString(24, 509, f"Buyer Name: {inv.buyer_name}")
    c.drawRightString(396, 509, f"Buyer TIN: {inv.buyer_tin}")
    for y, row in zip(
        (490, 462, 436),
        [("Description", "Qty", "Unit price", "Net")]
        + [
            (
                f"{x.description} ({x.tax})",
                str(int(x.quantity)),
                f"{x.unit_price:.2f}",
                f"{x.total:.2f}",
            )
            for x in inv.line_items
        ],
    ):
        c.drawString(24, y, row[0])
        for x, v in zip((236, 310, 396), row[1:]):
            c.drawRightString(x, y, v)
    c.line(24, 420, 396, 420)
    for y, label, amount in [
        (395, "Subtotal", inv.subtotal),
        (372, "VAT", inv.vat_amount),
        (344, "Total", inv.total_amount),
    ]:
        c.setFont("Helvetica-Bold" if y == 344 else "Helvetica", 12)
        c.drawString(24, y, label)
        c.drawRightString(396, y, f"{amount:.2f}")
    c.line(24, 326, 396, 326)
    c.setFont("Helvetica", 10)
    for i, key in enumerate(
        ("device_id", "fiscal_day", "receipt_counter", "verification_code")
    ):
        c.drawString(24, 297 - i * 23, key.replace("_", " ").title() + ":")
        c.drawString(24, 286 - i * 23, str(getattr(inv, key) or "—"))
    if inv.device_id and inv.verification_code:
        issued = date.fromisoformat(inv.invoice_date)
        payload = (
            f"https://fdms.zimra.co.zw/{inv.device_id:0>10}{issued:%d%m%Y}"
            f"{inv.receipt_counter:010d}{inv.verification_code}"
        )
        qr = qrcode.make(payload, box_size=6).get_image()
        c.drawImage(ImageReader(qr), 220, 125, 170, 170)
    c.drawString(24, 36, "DEMO ONLY   /   Fictional transaction   /   No tax claim")
    c.save()
    if path.suffix == ".pdf":
        path.write_bytes(buf.getvalue())
    else:
        with pdfplumber.open(buf) as doc:
            image = doc.pages[0].to_image(resolution=144, antialias=True).original
            if inv.confidence_score < 0.8:
                image.paste(
                    image.crop((0, 175, 840, 620)).filter(ImageFilter.GaussianBlur(3)),
                    (0, 175),
                )
            image.save(path)


def generate() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    truth = {}
    for n, (supplier, product, price, currency, case) in enumerate(CASES, 1):
        tax = {"zero": "zero_rated", "exempt": "exempt"}.get(case, "standard")
        issued = date(2025, 10, n)
        fee = 5 if currency == "USD" else 100
        net = price * 3 + fee
        vat = (
            round((net if tax == "standard" else fee) * float(vat_rate(issued)), 2)
            + (case == "vat-error") * 4
        )
        inv = ExtractedInvoice(
            supplier_name=supplier,
            invoice_number=f"ZW-{2100 + n}",
            invoice_date=issued.isoformat(),
            buyer_name="Demo Buyer",
            buyer_tin="2000123456",
            supplier_tin=str(2000000000 + n),
            device_id=None if case == "missing-device" else str(30000 + n),
            fiscal_day=72 + n,
            receipt_counter=n,
            verification_code=None if case == "missing-code" else f"AC29B00F1CDE{n:04}",
            currency=currency,
            subtotal=net + 3 * (case == "subtotal-error"),
            vat_amount=vat,
            total_amount=round(net + vat + 2 * (case == "total-error"), 2),
            confidence_score=0.64 if case == "blurry" else 0.98,
            line_items=[
                LineItem(
                    description=product,
                    quantity=3,
                    unit_price=price,
                    total=price * 3,
                    tax=tax,
                ),
                LineItem(description="Delivery", quantity=1, unit_price=fee, total=fee),
            ],
        )
        name = f"{n:02}-{currency}-{case}." + ("pdf" if n % 2 else "png")
        render(inv, SAMPLES / name)
        truth[name] = {
            "expected_status": "APPROVED"
            if case in ("valid", "zero", "exempt")
            else "FLAGGED",
            "invoice": inv.model_dump(exclude={"qr_payload_raw"}),
        }
    (DATA / "ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n")


if __name__ == "__main__":
    generate()
