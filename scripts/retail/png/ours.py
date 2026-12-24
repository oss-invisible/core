"""The same page on the engine INVPW_BINARY_PATH names, three seeds; printed."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from invisible_playwright import InvisiblePlaywright

PAGE = (Path(__file__).resolve().parent.parent / "png" / "page.html").read_bytes()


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


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
for seed in (42, 42):
    with InvisiblePlaywright(seed=seed, headless=True, binary_path=os.environ["INVPW_BINARY_PATH"]) as browser:
        page = browser.new_context().new_page()
        page.goto("http://127.0.0.1:%d/index.html" % server.server_address[1])
        page.wait_for_function("document.title === 'done'", timeout=60000)
        print("seed", seed, browser.version, json.dumps(page.evaluate("window.__result"), sort_keys=True))
server.shutdown()
