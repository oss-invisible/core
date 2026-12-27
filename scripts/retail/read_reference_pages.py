"""Study: read the pages whose references are compared by the browser tests on an official retail Firefox, warm.

    python scripts/retail/read_reference_pages.py --install DIR --out DIR [--cases NAME,NAME]

For each case (the host-gate page at DPR 1 and 1.5, the page-bytes probe) one profile is made and retail is launched
on it three times with a plain command line; the page posts its result to the local server. The first launch is the
cold one and is kept apart; the second and third are the warm ones. Every process of the install folder is ended
after each launch and counted.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_retail_capture import ProcessTable, end_all  # noqa: E402

PAGES = Path(__file__).resolve().parent / "reference_pages"

#: First-run pages kept away, so the page asked for is the one in front. None of these is read by a page.
BASE_PREFS = {
    "browser.aboutwelcome.enabled": False,
    "trailhead.firstrun.didSeeAboutWelcome": True,
    "browser.startup.homepage_override.mstone": "ignore",
    "browser.shell.checkDefaultBrowser": False,
    "datareporting.policy.dataSubmissionPolicyBypassNotification": True,
    "toolkit.telemetry.reportingpolicy.firstRun": False,
    # the retail build is the one fetched: it does not update itself (its updater.exe is removed too)
    "app.update.auto": False,
    "app.update.checkInstallTime": False,
    # a browser ended by force does not bring its page back on the next launch
    "browser.sessionstore.resume_from_crash": False,
    "toolkit.startup.max_resumed_crashes": -1,
}
#: What tests/_page_bytes_stock.py gives stock for the page-bytes probe.
BYTES_PREFS = {"webgl.force-enabled": True, "gfx.font_rendering.fallback.async": False}

CASES = (
    ("host-dpr1.0", "/?dpr1.0", {}),
    ("host-dpr1.5", "/?dpr1.5", {"layout.css.devPixelsPerPx": "1.5"}),
    ("bytes", "/bytes?bytes", BYTES_PREFS),
)

BYTES_PAGE = """<!doctype html><meta charset=utf-8><title>probe</title><body></body>
<script src="/probe.js"></script>
<script>
addEventListener('load', async () => {
  let out;
  try { out = {value: await window.__run()}; } catch (e) { out = {error: String(e)}; }
  await fetch('/result?bytes', {method: 'POST', body: JSON.stringify(out)});
});
</script>
"""


class State:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.body = b""


def server(state: State) -> ThreadingHTTPServer:
    host_page = (PAGES / "host_gate_page.html").read_bytes()
    probe = (PAGES / "page_bytes_probe.js").read_text(encoding="utf-8")
    probe_js = ("window.__run = () => (\n" + probe + "\n);\n").encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            body, kind = host_page, "text/html; charset=utf-8"
            if path == "/bytes":
                body = BYTES_PAGE.encode("utf-8")
            elif path == "/probe.js":
                body, kind = probe_js, "text/javascript; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            state.body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(204)
            self.end_headers()
            state.event.set()

        def log_message(self, *args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    return http


def user_js(prefs: dict) -> str:
    return "".join("user_pref(%s, %s);\n" % (json.dumps(k), json.dumps(v)) for k, v in prefs.items())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--cases", default=",".join(c[0] for c in CASES))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    firefox = args.install / "firefox.exe"
    state = State()
    http = server(state)
    table = ProcessTable()
    failed = []
    try:
        wanted = args.cases.split(",")
        assert set(wanted) <= {c[0] for c in CASES}, wanted
        for name, path, prefs in (c for c in CASES if c[0] in wanted):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                profile = Path(tmp) / "profile"
                profile.mkdir()
                for launch in ("cold", "warm1", "warm2"):
                    (profile / "user.js").write_text(user_js({**BASE_PREFS, **prefs}), encoding="utf-8")
                    state.event.clear()
                    url = "http://127.0.0.1:%d%s" % (http.server_address[1], path)
                    started = time.monotonic()
                    process = subprocess.Popen([str(firefox), "-no-remote", "-profile", str(profile), url],
                                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    got = state.event.wait(args.timeout)
                    time.sleep(3)  # let the browser write its profile before it is ended
                    left = end_all(table, args.install, process.pid)
                    print("%s %s: %s in %.0f s, %d processes left" % (name, launch, "result" if got else "TIMEOUT",
                                                                     time.monotonic() - started, len(left)), flush=True)
                    if not got or left:
                        failed.append("%s %s" % (name, launch))
                        break
                    (args.out / ("%s-%s.json" % (name, launch))).write_bytes(state.body)
    finally:
        http.shutdown()
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
