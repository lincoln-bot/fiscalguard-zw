"""Record the four-screen FiscalGuard UI from its last demo snapshot.

Requires git history, npm, backend dependencies including PyMuPDF and ZBar,
Playwright with Chromium, ffmpeg and ffprobe. Run python scripts/record_demo.py.
"""

import io
import tarfile
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8000"
UI = "http://127.0.0.1:4173"
OUTPUT = ROOT / "assets/fiscalguard_demo.mp4"
SIZE = dict(width=1920, height=1080)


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


def walkthrough(page, root):
    page.set_default_timeout(4000)
    page.goto(UI)
    page.locator(".arc").first.wait_for()
    page.evaluate("document.fonts.ready")
    # Keep the built-in illustrative overview while preparing the real sample ledger.
    headers = {"X-Workspace": page.evaluate("localStorage.fiscalWorkspace")}
    for sample in sorted((root / "data/sample_invoices").glob("0[1-6]-*")):
        result = page.request.post(
            f"{API}/api/audit/sample/{sample.name}", headers=headers
        )
        if result.json().get("state") != "APPROVED":
            raise RuntimeError(result.text())

    # Preserve the native scan animation long enough to read on fast local hardware.
    page.evaluate(
        """async api => {
      const original = window.fetch;
      // All preview requests in this walkthrough refer to the same receipt.
      const preview = await original(api+'/api/preview/sample/07-USD-vat-error.pdf',
        {headers:{'X-Workspace':localStorage.fiscalWorkspace}});
      if (!preview.ok) throw Error('Receipt preview unavailable');
      const image = await preview.blob();
      document.querySelector('main').style.minHeight = '110vh';
      window.fetch = async (...args) => {
        if (String(args[0]).includes('/api/preview/')) return new Response(image);
        const response = original(...args);
        if (String(args[0]).includes('/audit/sample/'))
          await new Promise(done => setTimeout(done, 2550));
        return response;
      };
      const pointer = document.createElement('div');
      pointer.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;filter:drop-shadow(0 2px 3px #0005)';
      pointer.innerHTML = '<svg width="28" height="34"><path fill="#17213a" stroke="white" stroke-width="2" d="M2 2L3 27L10 21L15 32L20 29L15 19L25 18Z"/></svg>';
      const mount = () => (document.querySelector('dialog[open]') || document.body).append(pointer);
      new MutationObserver(mount).observe(document.querySelector('dialog'),{attributes:true,attributeFilter:['open']});
      mount();
      document.addEventListener('mousemove', e => {
        pointer.style.transform = 'translate('+e.clientX+'px,'+e.clientY+'px)';
      });
    }""",
        API,
    )
    x, y = 1520, 395
    page.mouse.move(x, y)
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

    move((1150, 605), 1.6, 0.9, False)
    at(2)
    page.evaluate("window.scrollTo({top:90,behavior:'smooth'})")
    at(3.5)
    page.evaluate("window.scrollTo({top:0,behavior:'smooth'})")
    move(nav("Live Scanner"), 5)
    move(nav("Sample Invoices"), 6.35, 0.4)
    move(page.locator(".sample").filter(has_text="07-USD"), 7.45)
    page.locator(".dossier").wait_for()
    at(12.35)
    page.keyboard.press("Escape")
    move(nav("Exception Triage"), 13, 0.55)
    move(page.locator("tbody tr").first.locator("td").first, 14.55)
    page.locator(".detail").wait_for()
    at(16.35)
    page.evaluate(
        "document.querySelector('dialog').scrollTo({top:3000,behavior:'smooth'})"
    )
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response("**/resolve") as response:
        move(page.get_by_text("Reject invoice", exact=True), 17.95)
    if response.value.json()["state"] != "REJECTED":
        raise RuntimeError("Review failed")
    page.evaluate(
        "document.querySelector('dialog').scrollTo({top:0,behavior:'smooth'})"
    )
    at(19.25)
    page.keyboard.press("Escape")
    move(nav("Ledger"), 20)
    page.locator("tbody tr").nth(6).wait_for()
    move(page.get_by_text("Export CSV", exact=True), 22, 0.9, False)
    at(26.0)
    return time.monotonic() - origin


def record(tmp, root):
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
            elapsed = walkthrough(page, root)
        finally:
            page.context.close()
            browser.close()
        source = video.path()
    # Compensate for recorder lead-in observed against the navigation clicks.
    start = max(0, float(probe(source)["format"]["duration"]) - elapsed + 0.85)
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
    # Current main replaced the four screens. Build both matching services
    # in isolation without touching the checkout or the user's ledger.
    revision = "55f4700c496291a4a5cc2986e06cbe94509fcd95"
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        snapshot = sp.check_output(
            ["git", "archive", revision, "frontend", "backend", "src", "data"], cwd=ROOT
        )
        with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
            archive.extractall(root, filter="data")
        run_demo(root)


def run_demo(root):
    frontend = root / "frontend"
    sp.run(["npm", "ci"], cwd=frontend, check=True)
    sp.run(["npm", "pkg", "set", "scripts.preview=vite preview"], cwd=frontend, check=True)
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
                    [sys.executable, "-m", "uvicorn", "src.api:app", "--port", "8000"],
                    root,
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
                        env=dict(os.environ, FISCALGUARD_DB=str(Path(tmp) / "demo.db")),
                    )
                )
                ready(servers[-1], url)
            record(tmp, root)
        finally:
            for server in reversed(servers):
                if server.poll() is None:
                    os.killpg(server.pid, signal.SIGTERM)
                server.wait()


if __name__ == "__main__":
    main()
