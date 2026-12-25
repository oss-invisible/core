"""The engine of a train has no release yet: the host probes are served its archives from this machine.

Only the address changes. The download, the sha256 of the seal, the unpacking and the launch are the ones of `ensure_binary`;
the path through the release on GitHub is proved after the publication (user-install.yml).
"""
from __future__ import annotations

import functools
import http.server
import threading
from pathlib import Path

from invisible_core import download


def serve_archives(folder: str) -> str:
    """Point `ensure_binary` at the files of `folder`, served on 127.0.0.1. Returns the base address."""
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=folder)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % server.server_address[1]
    def urls(tag: str, asset_name: str) -> list:
        # the artifact `release-files` holds the archives under assets/, `asset-<system>` at its root
        found = next(Path(folder).rglob(asset_name))
        return ["%s/%s" % (base, found.relative_to(folder).as_posix())]

    download._resolve_asset_urls = urls
    return base
