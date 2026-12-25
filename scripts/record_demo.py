"""Run from the repo after npm ci in frontend and playwright install chromium.
Requires backend dependencies, Playwright, FFmpeg and ffprobe.
"""

import json
import os
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8110"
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


def walkthrough(page):
    page.set_default_timeout(10000)
    page.goto(UI)
    page.get_by_label("VAT period", exact=True).select_option("2025-10")
    page.evaluate("document.fonts.ready")
    headers = {"X-Workspace": page.evaluate("localStorage.fiscalWorkspace")}
    for n in (1, 2, 3, 4, 7, 9):
        sample = next((ROOT / "data/sample_invoices").glob(f"{n:02}-*"))
        result = page.request.post(
            f"{API}/api/audit/sample/{sample.name}", headers=headers
        )
        if not result.ok:
            raise RuntimeError(result.text())
    page.reload()
    page.locator("nav").get_by_role("link", name="Work Queue", exact=True).click()
    page.get_by_label("VAT period", exact=True).select_option("2025-10")
    page.get_by_text("Missing device ID", exact=True).wait_for()
    origin = time.monotonic()

    def at(seconds):
        page.wait_for_timeout(max(0, 1000 * (origin + seconds - time.monotonic())))

    def click(label):
        page.get_by_role("button", name=label, exact=True).first.click()

    at(2)
    click("Import TaRMS")
    at(3)
    page.locator("input[type=file]").set_input_files(
        {
            "name": "input-tax-2025-10.csv",
            "mimeType": "text/csv",
            "buffer": (
                b"supplier_tin,invoice_number,vat_amount,currency\n"
                b"2000000001,ZW-2101,6.15,USD\n"
                b"2000000002,ZW-2102,15.00,ZiG\n"
                b"2000000003,ZW-2103,35.00,USD\n"
            ),
        }
    )
    at(5)
    click("Import schedule")
    page.get_by_text("Differs: 35.00", exact=True).wait_for()
    at(7)
    click("Dismiss")
    at(8)
    click("Needs review")
    at(10)
    click("Request new invoice")
    page.get_by_label("Device ID", exact=True).wait_for()
    at(14)
    click("Close")
    at(15)
    click("At risk")
    at(16)
    click("Message supplier")
    at(19)
    click("Close")
    at(20)
    click("Ready to claim")
    at(22)
    click("Export schedule")
    at(24)
    with page.expect_download():
        click("Excel (.xlsx)")
    at(26)
    return time.monotonic() - origin


def record(tmp):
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
            elapsed = walkthrough(page)
        finally:
            page.context.close()
            browser.close()
        source = video.path()
    # Trim navigation and the initial offline audits.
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
    shutil.copyfile(dest, OUTPUT)


def main():
    frontend = ROOT / "frontend"
    sp.run(
        ["npm", "run", "build"],
        cwd=frontend,
        check=True,
        env=dict(os.environ, VITE_API_URL=API),
    )
    with tempfile.TemporaryDirectory() as tmp:
        servers = []
        try:
            for command, cwd, url in [
                (
                    [sys.executable, "-m", "uvicorn", "src.api:app", "--port", "8110"],
                    ROOT,
                    API,
                ),
                (
                    [
                        "npm",
                        "exec",
                        "--",
                        "vite",
                        "preview",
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
                        env=dict(os.environ, FISCALGUARD_DB=str(Path(tmp) / "demo.db")),
                    )
                )
                ready(servers[-1], url)
            record(tmp)
        finally:
            for server in reversed(servers):
                if server.poll() is None:
                    os.killpg(server.pid, signal.SIGTERM)
                server.wait()


if __name__ == "__main__":
    main()
