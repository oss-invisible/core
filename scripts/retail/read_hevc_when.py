"""Study: when does an official retail Firefox say it can play HEVC, on a Windows with no HEVC decoder.

    python scripts/retail/read_hevc_when.py --install DIR --out DIR

One profile is launched three times (cold, then warm twice). The page asks canPlayType, MediaSource and
mediaCapabilities several times, from the first script of the load to 26 s later, while the process types of the
browser and its PlatformDecoderModule log are kept. A second profile does the same with the GPU process forced on:
that is not a reference reading, it only tells whether the answer follows the GPU process's report.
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
from read_reference_pages import BASE_PREFS, user_js  # noqa: E402
from run_retail_capture import ProcessTable, end_all  # noqa: E402

PAGE = """<!doctype html><meta charset=utf-8><title>hevc</title><body></body>
<script>
const TYPES = ['video/mp4; codecs="hev1.1.6.L93.B0"', 'video/mp4; codecs="hvc1.1.6.L93.B0"',
               'video/mp4; codecs="avc1.42E01E"'];
const video = document.createElement('video');
async function read() {
  const out = {t: Math.round(performance.now()), canPlayType: TYPES.map(x => video.canPlayType(x)),
               mse: TYPES.map(x => MediaSource.isTypeSupported(x)), capabilities: []};
  for (const contentType of TYPES) {
    const r = await navigator.mediaCapabilities.decodingInfo({type: 'file', video:
      {contentType, width: 1280, height: 720, bitrate: 4000000, framerate: 30}});
    out.capabilities.push([r.supported, r.smooth, r.powerEfficient]);
  }
  return out;
}
(async () => {
  const out = [];
  try {
    for (const wait of [0, 1000, 5000, 20000]) {
      await new Promise(r => setTimeout(r, wait));
      out.push(await read());
    }
  } catch (e) { out.push({error: String(e)}); }
  await fetch('/result', {method: 'POST', body: JSON.stringify(out)});
})();
</script>
"""

CASES = (("retail", {}), ("gpu-process-forced", {"layers.gpu-process.force-enabled": True}))


def process_types(install: Path) -> list[str]:
    script = ("Get-CimInstance Win32_Process -Filter \"Name='firefox.exe'\" | "
              "ForEach-Object { ($_.CommandLine -split ' ')[-1] }")
    got = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=120)
    known = ("gpu", "rdd", "utility", "socket", "tab", "forkserver", "gmplugin")
    return sorted(word if word in known else "browser" for word in got.stdout.split())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"event": threading.Event(), "body": b""}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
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
    try:
        for name, prefs in CASES:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                profile = Path(tmp) / "profile"
                profile.mkdir()
                for launch in ("cold", "warm1", "warm2"):
                    (profile / "user.js").write_text(user_js({**BASE_PREFS, **prefs}), encoding="utf-8")
                    result["event"].clear()
                    log = args.out / ("%s-%s.moz_log" % (name, launch))
                    env = {**os.environ, "MOZ_LOG": "PlatformDecoderModule:4,timestamp,sync",
                           "MOZ_LOG_FILE": str(log)}
                    process = subprocess.Popen([str(args.install / "firefox.exe"), "-no-remote", "-profile",
                                                str(profile), url], env=env, stdin=subprocess.DEVNULL,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    got = result["event"].wait(300)
                    types = process_types(args.install)
                    time.sleep(3)
                    left = end_all(table, args.install, process.pid)
                    readings = json.loads(result["body"]) if got else None
                    (args.out / ("%s-%s.json" % (name, launch))).write_text(
                        json.dumps({"processes": types, "readings": readings}), encoding="utf-8")
                    print("%s %s processes=%s left=%d" % (name, launch, ",".join(types), len(left)), flush=True)
                    for r in readings or []:
                        print("   ", json.dumps(r), flush=True)
                    if not got or left:
                        failed.append("%s %s" % (name, launch))
                        break
    finally:
        http.shutdown()
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
