"""Generate deterministic fictional invoices for offline extraction."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import io
import json

from pdf2image import convert_from_bytes
from PIL import ImageFilter
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from src.config import DATA, SAMPLES, get_expected_vat_rate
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
    pdfmetrics.registerFont(TTFont("Vera", "Vera.ttf"))
    c = Canvas(buf, pagesize=(420, 636), invariant=1)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(24, 600, "SAMPLE ONLY / Fictional tax invoice")
    c.setFont("Vera", 13)
    for i, key in enumerate(
        (
            "supplier_name",
            "supplier_tin",
            "buyer_name",
            "buyer_tin",
            "invoice_number",
            "invoice_date",
            "currency",
        )
    ):
        c.drawString(
            24, 565 - i * 23, f"{key.replace('_', ' ').title()}: {getattr(inv, key)}"
        )
    c.line(24, 400, 396, 400)
    c.drawString(24, 378, "Description / Qty / Unit price / Net / Tax")
    for i, item in enumerate(inv.line_items):
        c.drawString(
            24,
            355 - i * 22,
            f"{item.description}  {item.quantity:g}  {item.unit_price:.2f}  {item.total:.2f}  {item.tax}",
        )
    for i, key in enumerate(("subtotal", "vat_amount", "total_amount")):
        c.drawString(
            24,
            300 - i * 22,
            f"{key.replace('_', ' ').title()}: {getattr(inv, key):.2f}",
        )
    for i, key in enumerate(
        ("device_id", "fiscal_day", "receipt_counter", "verification_code")
    ):
        c.drawString(24, 220 - i * 48, key.replace("_", " ").title() + ":")
        c.drawString(24, 200 - i * 48, str(getattr(inv, key) or "—"))
    c.save()
    if path.suffix == ".pdf":
        path.write_bytes(buf.getvalue())
    else:
        image = convert_from_bytes(buf.getvalue(), dpi=144)[0]
        if inv.confidence_score < 0.8:
            image.paste(
                image.crop((0, 0, 840, 920)).filter(ImageFilter.GaussianBlur(10))
            )
        image.save(path)


def generate() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    truth = {}
    for n, (supplier, product, price, currency, case) in enumerate(CASES, 1):
        tax = {"zero": "zero_rated", "exempt": "exempt"}.get(case, "standard")
        fee = 5 if currency == "USD" else 100
        net = price * 3 + fee
        vat = (
            round(
                (net if tax == "standard" else fee)
                * float(get_expected_vat_rate(f"2025-10-{n:02}")),
                2,
            )
            + (case == "vat-error") * 4
        )
        inv = ExtractedInvoice(
            supplier_name=supplier,
            buyer_name="Sample Buyer",
            buyer_tin="2000987654",
            invoice_number=f"ZW-{2100 + n}",
            invoice_date=f"2025-10-{n:02}",
            supplier_tin=str(2000000000 + n),
            device_id=None if case == "missing-device" else str(30000 + n),
            fiscal_day=72 + n,
            receipt_counter=n,
            verification_code=None
            if case == "missing-code"
            else f"AC29B88F1CDE{1220 + n}",
            currency=currency,
            subtotal=net + 3 * (case == "subtotal-error"),
            vat_amount=vat,
            total_amount=round(net + vat + 2 * (case == "total-error"), 2),
            confidence_score=0.64 if case == "blurry" else 0.9,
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
