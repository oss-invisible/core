"""The same page on the published invisible-playwright: what it answers, printed and written to OUT/result.json."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = (Path(__file__).resolve().parent / "page.html").read_bytes()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


def main() -> int:
    from invisible_playwright import InvisiblePlaywright

    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with InvisiblePlaywright(seed=4, headless=True) as browser:
        page = browser.new_context().new_page()
        page.goto("http://127.0.0.1:%d/index.html" % server.server_address[1])
        page.wait_for_function("document.title === 'done'", timeout=480000)
        result = page.evaluate("window.__result")
    server.shutdown()
    text = json.dumps(result, indent=1, sort_keys=True)
    (out / "result.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    raise SystemExit(main())
