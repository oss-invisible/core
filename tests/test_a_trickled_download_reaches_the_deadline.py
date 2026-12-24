"""A download that sends one byte and holds the line meets its deadline.

``iter_content(65536)`` hands nothing to the caller until it holds 64 KiB, so
the deadline after each piece was never looked at on a slow link: the per-read
timeout does not trip while bytes keep coming, and the download never ended.

A local server sends the bytes. urllib3 2 has ``read1`` on its response;
urllib3 1, which ``requests`` still allows, does not, so every case runs on both
roads. The clock of the download is faked and no case waits a number of seconds:
the server holds the connection until the client closes it.
"""
from __future__ import annotations

import gzip
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
import urllib3.response

from _download_clock import fake_download_clock
from invisible_core import download

pytestmark = pytest.mark.unit

BODY = b"0123456789" * 3


@pytest.fixture(params=["read1 of urllib3", "read1 of http.client"], ids=["urllib3", "http-client"])
def road(request, monkeypatch):
    if request.param == "read1 of http.client":
        monkeypatch.setattr(urllib3.response.HTTPResponse, "read1", None, raising=False)


@pytest.fixture
def serve(monkeypatch):
    """``serve(body, length=..., hold=..., headers=...)`` -> the URL of a server
    that sends ``body`` under a ``Content-Length`` of ``length``."""
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    servers = []

    def start(body, *, length=None, hold=False, headers=()):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body) if length is None else length))
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()
                if hold:
                    try:
                        self.connection.recv(1)  # returns when the client closes
                    except OSError:
                        pass

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}/engine.zip"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_one_byte_and_a_held_line_meet_the_deadline(road, serve, tmp_path, monkeypatch):
    url = serve(b"x", length=100, hold=True)
    fake_download_clock(monkeypatch, [0, 99])
    monkeypatch.setenv(download.DOWNLOAD_DEADLINE_ENV, "10")
    dst = tmp_path / "engine.zip"
    with pytest.raises(RuntimeError, match="deadline: 1 of 100 bytes"):
        download._download_once(url, dst)
    assert not dst.exists()


def test_a_body_that_ends_early_is_an_error_that_is_asked_again(road, serve, tmp_path):
    url = serve(BODY, length=len(BODY) + 10)
    with pytest.raises(requests.exceptions.ChunkedEncodingError) as exc:
        download._download_once(url, tmp_path / "engine.zip")
    assert download._is_transient(exc.value)


@pytest.mark.parametrize("sent,headers", [
    (BODY, ()),
    (gzip.compress(BODY), (("Content-Encoding", "gzip"),)),
], ids=["plain", "gzip"])
def test_the_whole_body_arrives_as_before(road, serve, tmp_path, sent, headers):
    seen = []
    dst = tmp_path / "engine.zip"
    download._download_once(serve(sent, headers=headers), dst,
                            progress=lambda done, total: seen.append((done, total)))
    assert dst.read_bytes() == BODY
    assert seen[-1] == (len(BODY), len(sent))
