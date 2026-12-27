"""Study: read on an official retail Firefox, warm, what the wrapper's font-names test keeps as its record.

    python scripts/retail/read_font_names.py --install DIR --out DIR

The page, its functions and the names are those of the test (reference_pages/font_names_input.json, taken from its source); a driver
in the page calls them in the order the test calls them. Two profiles, as the test uses two browsers: ``names`` (the names, the
faces, the variable axes) and ``family`` (the variable families first, then their optical names, in the page, a worker and a frame of
another site). Each profile is launched three times with a plain command line; the first launch is the cold one and is kept apart, the
second and third are the warm ones. fonts.json says which of the font files of the record are on this Windows byte for byte.
"""
from __future__ import annotations

import argparse
import configparser
import hashlib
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
from read_reference_pages import BASE_PREFS, user_js  # noqa: E402
from run_retail_capture import ProcessTable, end_all  # noqa: E402

PAGES = Path(__file__).resolve().parent / "reference_pages"

#: The order of _measure and _measure_family_first of the test. It runs in the top page only, never in the frame.
DRIVER = """
(async () => {
  if (window.parent !== window || !location.search) return;
  const C = __C__;
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const call = async (fn, arg) => { await sleep(100); await window[fn](arg); return window.result; };
  const until = async (test, seconds) => {
    const end = performance.now() + seconds * 1000;
    for (;;) {
      if (await test()) return true;
      if (performance.now() >= end) return false;
      await sleep(500);
    }
  };
  const plain = names => names.map(n => [n, 400, "normal"]);
  const out = {};
  try {
    const before = await call("readLocal", C.LOCAL_NAMES);
    document.body.style.fontFamily = '"' + C.TRIGGER + '",monospace';
    document.body.offsetWidth;
    out.changed = await until(async () => JSON.stringify(await call("readLocal", C.LOCAL_NAMES)) !== JSON.stringify(before), 30);
    if (location.search === "?names") {
      out.before = before;
      out.after = await call("readLocal", C.LOCAL_NAMES);
      out.warm = await until(async () => {
        const r = await call("readAll", [C.WARM[0], C.NONE]);
        return r[C.WARM[0]][1] !== r[C.NONE][1];
      }, 60);
      out.localized = await call("readFaces", plain(C.LOCALIZED));
      out.names = await call("readAll", C.ALIASES.concat(C.FAMILIES, C.WARM));
      out.faces = await call("readFaces", C.FACES);
      out.axes = await call("readAxes", C.AXES);
    } else {
      out.warm = await until(async () => {
        const r = await call("readAll", C.WARM.concat([C.NONE]));
        return C.WARM.every(n => r[n][1] !== r[C.NONE][1]);
      }, 60);
      const asked = C.FAMILY_FIRST.concat(C.KEPT_AFTER_THE_FAMILY, [C.NONE]);
      out.family_first = await call("readAll", asked);
      out.family_first_worker = await call("readWorker", asked);
      out.family_first_frame = await call("readFrame", asked);
    }
  } catch (e) {
    out.error = String(e) + " " + (e && e.stack);
  }
  await fetch("/result" + location.search, {method: "POST", body: JSON.stringify(out)});
})();
"""


class State:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.body = b""


def server(state: State, data: dict) -> ThreadingHTTPServer:
    constants = {k: v for k, v in data.items() if k not in ("PAGE", "fonts", "source")}
    injected = json.dumps(constants).replace("</", "<\\/")
    page = (data["PAGE"] + "<script>" + DRIVER.replace("__C__", injected) + "</script>").encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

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


def font_files(record: dict) -> dict:
    system = Path(os.environ["WINDIR"]) / "Fonts"
    other = {}
    for name, sha in record.items():
        path = system / name
        here = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if here != sha:
            other[name] = here
    return {"of_the_record": len(record), "otherwise_here": other}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--timeout", type=float, default=300.0)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    data = json.loads((PAGES / "font_names_input.json").read_text(encoding="utf-8"))
    application = configparser.ConfigParser(interpolation=None)
    application.read(args.install / "application.ini", encoding="utf-8")
    (args.out / "application.json").write_text(json.dumps({k: application["App"][k] for k in ("Version", "BuildID")}), encoding="utf-8")
    (args.out / "fonts.json").write_text(json.dumps(font_files(data["fonts"]), indent=1), encoding="utf-8")
    firefox = args.install / "firefox.exe"
    state = State()
    http = server(state, data)
    table = ProcessTable()
    failed = []
    try:
        for name in ("names", "family"):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                profile = Path(tmp) / "profile"
                profile.mkdir()
                for launch in ("cold", "warm1", "warm2"):
                    prefs = {**BASE_PREFS, "layout.css.devPixelsPerPx": "1.0"}
                    (profile / "user.js").write_text(user_js(prefs), encoding="utf-8")
                    state.event.clear()
                    url = "http://127.0.0.1:%d/?%s" % (http.server_address[1], name)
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
