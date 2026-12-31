"""Synthetic capture, OCR and multipart evidence. No provider calls."""

from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

import numpy as np
import pytest
import qrcode
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from src.api import app
from src.extractor import decode_qr, extract_invoice, offline, render_document
from src.ingest import Ledger
from src.scanning import enhance, pack_photos, unpack_photos
from src.validator import validate_invoice


def png(color="white"):
    buf = BytesIO()
    Image.new("RGB", (320, 400), color).save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "day,expected",
    [
        ("02/11/2026 14:33", "2026-11-02"),
        ("31-01-2026", "2026-01-31"),
        ("2026/03/17", "2026-03-17"),
        ("5 Feb 2026", "2026-02-05"),
        ("02/29/2024", ""),
        ("12/31/2026", ""),
        ("31/02/2026", ""),
    ],
)
def test_day_first(day, expected):
    assert offline("Transaction Date:\n" + day).invoice_date == expected


def test_retail_variants():
    text = """Merchant: Sample
INV #
TEST-3
Sale Date: 02/11/2026
A = 15.5%
B = Zero Rated
C = Exempt
Beans
2 @ 1,200.00 2 400.00 A
Tea 0.5 x 10.00 5.00 B
Soap 1 2.00 2.00 C
Till 3 99.00 297.00
Loyalty points 1 20.00 20.00
Cashier 1 4.00 4.00
Promo 2 2.00 4.00
Net Amount: 2 407.00
VAT @ 15.5% 372.00
Amount Due: ZWG 2,779.00
Thank you 1 20.00 20.00"""
    inv = offline(text)
    assert inv.raw_text == text and inv.invoice_number == "TEST-3"
    assert inv.currency == "ZiG"
    assert [line.tax for line in inv.line_items] == ["standard", "zero_rated", "exempt"]
    assert inv.line_items[0].total == 2400
    assert (inv.subtotal, inv.vat_amount, inv.total_amount) == (2407, 372, 2779)
    assert validate_invoice(inv).math_check == "MIXED_VAT_VALID"


def test_missing_and_conflicting_evidence():
    inv = offline("Shop\nBread 2 @ 5.00 10.00 A\nTotal 10.00\nTotal 11.00")
    assert inv.total_amount is None and inv.scan_warnings
    assert inv.field_confidence["total_amount"] == 0
    assert inv.line_items[0].tax == "unknown"
    assert inv.field_confidence["line_items.0.tax"] == 0
    assert validate_invoice(inv).status == "FLAGGED"


def test_crop_and_restore_faded_paper():
    im = Image.new("L", (800, 1000), 30)
    d = ImageDraw.Draw(im)
    d.polygon([(110, 50), (690, 100), (730, 900), (70, 970)], fill=210)
    for y in range(200, 850, 50):
        d.rectangle((180, y, 570, y + 7), fill=175)
    before = im.tobytes()
    clean = enhance(im)
    assert im.tobytes() == before
    assert 520 < clean.width < 760 and clean.height < 1000
    assert np.ptp(np.array(clean)[120:680, 120:480]) > 100


def test_read_real_rotated_qr():
    payload = "https://fdms.zimra.co.zw/0000001234020120260000000042" + "ABCD" * 4
    im = Image.new("RGB", (900, 1200), "white")
    code = qrcode.make(payload, box_size=4).get_image().rotate(90)
    im.paste(code, (630, 940))
    assert decode_qr(im) == payload


def test_mixed_a4_pdf_uses_each_page():
    out = BytesIO()
    pdf = Canvas(out, pagesize=A4)
    pdf.drawString(40, 780, "Invoice No: A4-1")
    pdf.drawString(40, 750, "Date: 19/02/2026")
    pdf.showPage()
    pdf.showPage()
    pdf.save()
    with (
        patch(
            "src.extractor._ocr",
            side_effect=[("", 0.9), ("Tea 1 5.00 5.00\nTotal: 5.00", 0.95)],
        ),
        patch("src.extractor.decode_qr", return_value=None),
    ):
        inv = extract_invoice(out.getvalue())
    assert inv.invoice_number == "A4-1" and inv.invoice_date == "2026-02-19"
    assert inv.line_items[0].description == "Tea" and inv.total_amount == 5
    assert "\f" in inv.raw_text


def test_parts_upload_preserves_originals_and_requires_review(
    tmp_path, auth, monkeypatch
):
    path = tmp_path / "scan.db"
    workspace = str(uuid4())
    monkeypatch.setenv("FISCALGUARD_DB", str(path))
    ledger = Ledger(path, workspace)
    ledger.configure_buyer("2" * 10)
    originals = [png(), png("gray")]
    overlap = "Bread 1 2.00 2.00\nSoap 1 3.00 3.00"
    files = [
        ("file", ("first.png", originals[0])),
        ("parts", ("second.png", originals[1])),
    ]
    with (
        TestClient(
            app, headers={"X-Workspace": workspace, "Authorization": auth}
        ) as client,
        patch("src.extractor.online") as ai,
        patch(
            "src.extractor._ocr",
            side_effect=[
                ("Example\n" + overlap, 0.93),
                ("", 0),
                (overlap + "\nTotal 5.00", 0.96),
            ],
        ),
        patch("src.extractor.decode_qr", return_value=None),
        patch("src.extractor.enhance", side_effect=lambda im: im),
    ):
        result = client.post("/api/audit/upload", files=files)
        assert result.status_code == 200, result.text
        row = result.json()
        assert len(row["extracted"]["line_items"]) == 2
        assert row["extracted"]["raw_text"].count("Bread") == 2
        assert row["state"] == "FLAGGED" and row["extracted"]["scan_warnings"]
        assert list(unpack_photos(ledger.source(row["id"]))) == originals
        assert client.get("/api/preview/" + str(row["id"])).status_code == 200
        ai.assert_not_called()


def test_multi_qr_and_arithmetic_conflicts():
    code = "https://fdms.zimra.co.zw/0000001234020120260000000042" + "ABCD" * 4
    with (
        patch("src.extractor.decode_qr", side_effect=[code, code[:-1] + "1"]),
        patch(
            "src.extractor._ocr",
            return_value=(
                "Example\nDate: 03/01/2026\nBread 2 5.00 10.00\nSubtotal 10.00\nVAT 1.00\nTotal 11.00",
                0.97,
            ),
        ),
    ):
        inv = extract_invoice(pack_photos([png(), png("gray")]))
    reasons = " ".join(validate_invoice(inv).failure_reasons)
    assert (
        "Different fiscal QR" in reasons
        and "QR date" in reasons
        and "VAT mismatch" in reasons
    )


def test_confidence_uses_ocr_row_quality():
    def ocr(im):
        im.info["ocr_scores"] = [("VAT 1.55", 0.51), ("Total 11.55", 0.99)]
        return "Shop\nVAT 1.55\nTotal 11.55", 0.90

    with patch("src.extractor._ocr", side_effect=ocr):
        inv = extract_invoice(png())
    assert inv.field_confidence["vat_amount"] == 0.51
    assert "Low OCR confidence" in inv.scan_warnings[0]
    assert inv.field_confidence["total_amount"] == 0.99
    assert inv.field_confidence["invoice_number"] == 0
    assert render_document(png()).size == (320, 400)


def test_disagreeing_ocr_passes_do_not_choose_a_total():
    with patch(
        "src.extractor._ocr",
        side_effect=[("Shop\nTotal: 4.00", 0.7), ("Shop\nTotal: 9.00", 0.96)],
    ):
        inv = extract_invoice(png())
    assert inv.total_amount is None
    assert "4.00" in inv.raw_text and "9.00" in inv.raw_text
    assert inv.field_confidence["total_amount"] == 0
    assert any("OCR readings disagree" in problem for problem in inv.scan_warnings)
