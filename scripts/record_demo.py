"""Run from a checkout with backend dependencies, Playwright Chromium and ffmpeg."""

import hashlib
import io
import json
import os
import secrets
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEMO_KEY = secrets.token_urlsafe(32)
API = "http://127.0.0.1:8000"
UI = "http://127.0.0.1:4173"
OUTPUT = ROOT / "assets/fiscalguard_demo.mp4"
SIZE = {"width": 1920, "height": 1080}


def probe(path):
    return json.loads(
        sp.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                path,
            ]
        )
    )


def verify(info):
    stream = info["streams"][0]
    if stream.get("pix_fmt") != "yuv420p":
        raise ValueError("Unexpected pixel format")
    if (
        stream["codec_name"],
        stream["width"],
        stream["height"],
        stream["avg_frame_rate"],
        int(stream["nb_frames"]),
    ) != ("h264", 1920, 1080, "30/1", 750):
        raise ValueError("Unexpected video format")
    if abs(float(info["format"]["duration"]) - 25) > 0.04:
        raise ValueError("Unexpected duration")


def ready(process, url):
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError(f"Server exited before serving {url}")
        try:
            with urlopen(url, timeout=1):
                return
        except OSError:
            time.sleep(0.2)
    raise TimeoutError(url)


def seed(db, workspace):
    """Supply deterministic extraction fixtures, then run real checks and reviews."""
    from datetime import datetime
    from unittest.mock import patch

    import qrcode
    from openpyxl import Workbook
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    from src.config import HARARE, vat_rate
    from src.ingest import Ledger
    from src.schemas import ExtractedInvoice

    ledger = Ledger(db, workspace)
    ledger.configure_buyer("2000123456")
    today = datetime.now(HARARE).date()
    book = Workbook()
    sheet = book.active
    sheet.append(["supplier_tin", "invoice_number", "vat_amount", "currency"])
    base = json.loads((ROOT / "data/ground_truth.json").read_text())[
        "01-USD-valid.pdf"
    ]["invoice"]
    for number, (supplier, product, price) in enumerate(
        [
            ("Harare Hardware", "Cement delivery", 840),
            ("Bulawayo Office Supplies", "Printer cartridges", 320),
            ("Mutare Timber Traders", "Pine boards", 540),
        ],
        1,
    ):
        issued = today.replace(day=max(1, today.day - number))
        vat = float(vat_rate(issued) * price)
        code = f"AC29B00F1CDE{number:04}"
        device = 30000 + number
        qr = f"https://fdms.zimra.co.zw/{device:010}{issued:%d%m%Y}{number:010}{code}"
        inv = ExtractedInvoice(
            **{
                **base,
                "supplier_name": supplier,
                "supplier_tin": str(2000000000 + number),
                "invoice_number": f"ZW-{2100 + number}",
                "invoice_date": issued.isoformat(),
                "buyer_name": "Mbare Trading",
                "buyer_tin": None if number == 3 else "2000123456",
                "device_id": str(device),
                "receipt_counter": number,
                "verification_code": code,
                "qr_payload_raw": qr,
                "subtotal": price,
                "vat_amount": vat,
                "total_amount": price + vat,
                "line_items": [
                    {
                        "description": product,
                        "quantity": 1,
                        "unit_price": price,
                        "total": price,
                    }
                ],
            }
        )
        pdf = io.BytesIO()
        canvas = Canvas(pdf)
        for i, line in enumerate(
            [
                supplier,
                f"Sample tax invoice {inv.invoice_number}   {issued}",
                f"Supplier TIN {inv.supplier_tin}",
                f"Buyer {inv.buyer_name}   {inv.buyer_tin or ''}",
                f"1 x {product}   USD {price:.2f}",
                f"VAT {vat_rate(issued):.1%}   USD {vat:.2f}",
                f"Total USD {price + vat:.2f}",
                f"Device {device}   Day {inv.fiscal_day}   Receipt {number}",
                code,
            ]
        ):
            canvas.drawString(60, 760 - 26 * i, line)
        canvas.drawImage(ImageReader(qrcode.make(qr).get_image()), 60, 350, 170, 170)
        canvas.save()
        # Model a missed TIN, then log its correction against the printed invoice.
        extracted = inv.model_copy(update={"buyer_tin": None}) if number == 1 else inv
        with patch("src.ingest.extract_invoice", return_value=extracted):
            key, _ = ledger.audit(inv.invoice_number + ".pdf", pdf.getvalue(), "Demo")
        if number == 1:
            ledger.review(
                key,
                0,
                inv,
                edited_by="T. Moyo",
                reason="Confirmed buyer TIN on original receipt",
            )
            sample = pdf.getvalue()
        if number != 2:
            sheet.append([inv.supplier_tin, inv.invoice_number, vat, inv.currency])
    schedule = io.BytesIO()
    book.save(schedule)
    return sample, schedule.getvalue()


def walkthrough(page, fixtures):
    workspace, sample, schedule = fixtures
    page.set_default_timeout(5000)
    headers = {"X-Workspace": workspace, "Authorization": "Bearer " + DEMO_KEY}
    result = page.request.post(
        API + "/api/tarms/import",
        headers=headers,
        multipart={
            "file": {
                "name": "TaRMS.xlsx",
                "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "buffer": schedule,
            }
        },
    )
    if not result.ok:
        raise RuntimeError(result.text())
    report = page.request.get(API + "/api/work-queue", headers=headers).json()
    if (
        report["counts"] != {"Ready to claim": 1, "At risk": 1, "Needs review": 1}
        or report["audit_count"] != 1
    ):
        raise RuntimeError(report)
    print("Demo report ready",flush=True)
    page.add_init_script(f"localStorage.fiscalWorkspace = '{workspace}'")
    page.goto(UI + "#overview")
    page.locator("#credential").fill(DEMO_KEY)
    page.get_by_text("Sign in",exact=True).click()
    page.locator(".network").wait_for()
    page.evaluate("document.fonts.ready")
    page.evaluate(
        """() => {
      const pointer = document.createElement('div');
      pointer.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;filter:drop-shadow(0 2px 3px #0005)';
      pointer.innerHTML = '<svg width="28" height="34"><path fill="#17213a" stroke="white" stroke-width="2" d="M2 2L3 27L10 21L15 32L20 29L15 19L25 18Z"/></svg>';
      const mount = () => (document.querySelector('dialog[open]') || document.body).append(pointer);
      new MutationObserver(() => {
        const parent = document.querySelector('dialog[open]') || document.body;
        if (pointer.parentNode !== parent) mount();
      }).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['open']});
      mount();
      document.addEventListener('mousemove', e => {
        pointer.style.transform = 'translate('+e.clientX+'px,'+e.clientY+'px)';
      });
    }""",
    )
    x, y = 950, 525
    page.mouse.move(x, y, steps=25)
    page.wait_for_timeout(650)
    origin = time.monotonic()

    def at(seconds):
        page.wait_for_timeout(max(0, 1000 * (origin + seconds - time.monotonic())))

    def move(target, end, duration=0.65, click=True):
        nonlocal x, y
        at(end - duration)
        if isinstance(target, tuple):
            u, v = target
        else:
            box = target.bounding_box()
            u, v = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        if not (0 < v < 1080):
            raise ValueError(f"Offscreen target {target} at {v}")
        while True:
            t = min(1, max(0, 1 + (time.monotonic() - origin - end) / duration))
            f = t * t * (3 - 2 * t)
            page.mouse.move(x + (u - x) * f, y + (v - y) * f + 100 * f * (1 - f))
            if t == 1:
                break
            time.sleep(0.012)
        x, y = u, v
        if click:
            page.mouse.click(x, y, delay=55)

    def nav(label):
        return page.locator("nav").get_by_text(label, exact=True)

    def node(label):
        return page.locator(f'.node[aria-label="{label}"] .tile')

    move(node("Upload & Scan"), 0.8, 0.65, False)
    move(node("TaRMS Sync"), 2.85, 0.8, False)
    move(node("Work Queue"), 4.75, 0.65, False)
    at(6)
    page.mouse.click(x, y)
    for end, label in [
        (7.55, "Harare Hardware"),
        (9.5, "Not in TaRMS"),
        (11.45, "Missing buyer TIN"),
    ]:
        move(page.locator("tbody").get_by_text(label, exact=True), end, click=False)
    move(page.locator("header").get_by_text("Add Receipts", exact=True), 13)
    dialog = page.locator("dialog[open]")
    dialog.locator("input[type=file]").first.set_input_files(
        {
            "name": f"ZW-2101 · {report['rate']:.1%} VAT · FDMS QR.pdf",
            "mimeType": "application/pdf",
            "buffer": sample,
        }
    )
    method = dialog.locator("select")
    move(method, 14.8, click=False)
    method.select_option("Gemini")
    move(dialog.locator(".external"), 16.1, click=False)
    move(dialog.get_by_label("Close"), 18.25)
    move(nav("TaRMS Reconcile"), 19, 0.55)
    page.locator("table.matching").wait_for()
    move(page.get_by_role("columnheader", name="TaRMS VAT"), 20.45, click=False)
    move(nav("Audit Log"), 22.35)
    page.get_by_text("T. Moyo", exact=True).wait_for()
    at(26)
    return time.monotonic() - origin


def record(tmp, fixtures):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        binary = pw.chromium.executable_path
        if not Path(binary).exists():
            binary = shutil.which("chromium")
        browser = pw.chromium.launch(executable_path=binary)
        page = browser.new_page(
            viewport=SIZE, record_video_dir=tmp, record_video_size=SIZE
        )
        video = page.video
        try:
            elapsed = walkthrough(page, fixtures)
        finally:
            page.context.close()
            browser.close()
        source = video.path()
    # Trim setup and the Excel import, retaining the full first hover.
    start = max(0, float(probe(source)["format"]["duration"]) - elapsed)
    dest = Path(tmp) / OUTPUT.name
    sp.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            str(start),
            "-i",
            source,
            "-vf",
            "fps=30,tpad=stop_mode=clone:stop_duration=1",
            "-frames:v",
            "750",
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            dest,
        ],
        check=True,
    )
    verify(probe(dest))
    sp.run(
        ["ffmpeg", "-v", "error", "-xerror", "-i", dest, "-f", "null", "-"], check=True
    )
    OUTPUT.parent.mkdir(exist_ok=True)
    shutil.copyfile(dest, OUTPUT)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        frontend = Path(tmp) / "frontend"
        shutil.copytree(
            ROOT / "frontend",
            frontend,
            ignore=shutil.ignore_patterns("dist", "node_modules"),
        )
        run_demo(frontend, tmp)


def run_demo(frontend, tmp):
    os.environ["FISCALGUARD_DB_KEY"]=secrets.token_hex(32)
    workspace = str(uuid.uuid4())
    fixtures = (workspace, *seed(Path(tmp) / "demo.db", workspace))
    sp.run(["npm", "ci"], cwd=frontend, check=True)
    sp.run(
        ["npm", "pkg", "set", "scripts.preview=vite preview"], cwd=frontend, check=True
    )
    sp.run(
        ["npm", "run", "build"],
        cwd=frontend,
        check=True,
        env=dict(os.environ, VITE_API_URL=API),
    )
    servers = []
    try:
        for command, cwd, url in [
            (
                [sys.executable, "-m", "uvicorn", "src.api:app", "--port", "8000"],
                ROOT,
                API,
            ),
            (
                [
                    "npm",
                    "run",
                    "preview",
                    "--",
                    "--port",
                    "4173",
                    "--strictPort",
                    "--host",
                    "127.0.0.1",
                ],
                frontend,
                UI,
            ),
        ]:
            servers.append(
                sp.Popen(
                    command,
                    cwd=cwd,
                    start_new_session=True,
                    env=dict(
                        os.environ,
                        FISCALGUARD_ACCOUNTS=json.dumps([dict(name="Demo",role="admin",workspace=workspace,digest=hashlib.sha256(DEMO_KEY.encode()).hexdigest())]),
                        FISCALGUARD_DB=str(Path(tmp) / "demo.db"),
                    ),
                )
            )
            ready(servers[-1], url)
        record(tmp, fixtures)
    finally:
        for server in reversed(servers):
            if server.poll() is None:
                os.killpg(server.pid, signal.SIGTERM)
            server.wait()


if __name__ == "__main__":
    main()
