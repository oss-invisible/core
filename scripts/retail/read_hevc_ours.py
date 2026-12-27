"""Study: the HEVC answers of OUR engine in the first seconds, configured as the product configures it.

    python scripts/retail/read_hevc_ours.py --install DIR --out DIR

The page is the one of read_hevc_when.py, asked the same way. Two ways of opening it, both with the prefs the core
composes for a seed:
  cmdline  the URL on the command line of the launch (`build_launch_plan`), as the retail probe does: the page is
           born with the browser. One profile, launched cold, then warm twice.
  juggler  the browser of the product (`juggler.instance.launch`), then `goto` at once: what a driven session loads.
           Three launches.
`age_ms` is the time from the start of the launch to the moment the page is asked of the server.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from read_hevc_when import PAGE, process_types  # noqa: E402
from run_retail_capture import ProcessTable, end_all  # noqa: E402

from invisible_core._fpforge import generate_profile  # noqa: E402
from invisible_core._geo import prepare_session_geo  # noqa: E402
from invisible_core.juggler import instance  # noqa: E402
from invisible_core.launch import build_launch_plan  # noqa: E402
from invisible_core.prefs import compose_session_prefs  # noqa: E402

SEED = 1
ZONE, LOCALE = "Europe/Rome", "en-US"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    binary = str(args.install / "firefox.exe")
    result = {"event": threading.Event(), "body": b"", "asked": 0.0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/" and not result["asked"]:
                result["asked"] = time.monotonic()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.encode("utf-8"))

        def do_POST(self):
            result["body"] = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(204)
            self.end_headers()
            result["event"].set()

        def log_message(self, *args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/" % http.server_address[1]
    table = ProcessTable()
    failed = []

    def reset(name: str, launch: str) -> Path:
        result["event"].clear()
        result["asked"] = 0.0
        log = args.out / ("%s-%s.moz_log" % (name, launch))
        os.environ["MOZ_LOG"] = "PlatformDecoderModule:4,timestamp,sync"
        os.environ["MOZ_LOG_FILE"] = str(log)
        return log

    def report(name: str, launch: str, started: float, got: bool, types: list, left: list) -> None:
        readings = json.loads(result["body"]) if got else None
        age = round((result["asked"] - started) * 1000) if result["asked"] else None
        (args.out / ("%s-%s.json" % (name, launch))).write_text(
            json.dumps({"processes": types, "age_ms": age, "readings": readings}), encoding="utf-8")
        print("%s %s age_ms=%s processes=%s left=%d" % (name, launch, age, ",".join(types), len(left)), flush=True)
        for r in readings or []:
            print("   ", json.dumps(r), flush=True)
        if not got or left:
            failed.append("%s %s" % (name, launch))

    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            profile = Path(tmp) / "profile"
            profile.mkdir()
            for launch in ("cold", "warm1", "warm2"):
                log = reset("cmdline", launch)
                plan = build_launch_plan(SEED, profile_dir=profile, binary_path=binary, url=url,
                                         timezone=ZONE, locale=LOCALE)
                env = {**plan.env, "MOZ_LOG": "PlatformDecoderModule:4,timestamp,sync", "MOZ_LOG_FILE": str(log)}
                started = time.monotonic()
                process = subprocess.Popen(plan.argv, env=env, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                got = result["event"].wait(300)
                types = process_types(args.install)
                time.sleep(3)
                left = end_all(table, args.install, process.pid)
                report("cmdline", launch, started, got, types, left)
        for launch in ("first", "second", "third"):
            reset("juggler", launch)
            geo = prepare_session_geo(ZONE, None, LOCALE, seed=SEED, udp_stun_servers=None)
            prefs = compose_session_prefs(
                generate_profile(seed=SEED), locale=geo.locale, timezone=geo.timezone, proxy=None,
                survive_hard_kill=True, show_cursor=None, invisible_libraries=True, virtual_display=False).prefs
            started = time.monotonic()
            browser = instance.launch(binary, prefs=prefs, headless=False, exit=geo.exit, seed=SEED)
            try:
                page = browser.new_context().new_page()
                page.lifecycle.goto(url)
                got = result["event"].wait(300)
                types = process_types(args.install)
            finally:
                browser.close()
            left = end_all(table, args.install, None)
            report("juggler", launch, started, got, types, left)
    finally:
        http.shutdown()
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
