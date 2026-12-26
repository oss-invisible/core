#!/usr/bin/env python3
"""Which Firefox release this branch serves, and the capture requests that follow it.

    python scripts/retail/port_release.py                      prints the release: engine_port.json while a port is
                                                               open, else the bundled seal
    python scripts/retail/port_release.py --released           prints the release of the bundled seal, the one a
                                                               port leaves
    python scripts/retail/port_release.py --captures 162.0.2   writes that release into captures/REQUEST.json
                                                               (add --geometry for WINDOW_GEOMETRY_REQUEST.json
                                                               too, --gfx for GFX_REQUEST.json)

The retail captures run when a request file changes, so a port changes the release there once, with this command;
the tests refuse a request of any release other than the one the branch serves once engine_port.json names it.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Optional

import capture_request

ROOT = Path(__file__).resolve().parents[2]
SEAL = Path("src") / "invisible_core" / "seal.json"
PORT = Path("engine_port.json")
REQUEST = Path("captures") / "REQUEST.json"
GEOMETRY = Path("captures") / "WINDOW_GEOMETRY_REQUEST.json"
GFX = Path("captures") / "GFX_REQUEST.json"
FIELD = re.compile(r'("firefox_version"\s*:\s*")[^"]*(")')


def released(root: Path = ROOT) -> str:
    """The release of the engine the bundled seal names: the one a port leaves."""
    return json.loads((root / SEAL).read_text(encoding="utf-8"))["upstream_version"]


def served(root: Path = ROOT) -> str:
    """The release the branch is for: engine_port.json's while a port is open, else the bundled seal's."""
    if (root / PORT).is_file():
        return json.loads((root / PORT).read_text(encoding="utf-8"))["upstream_version"]
    return released(root)


def write_request(path: Path, version: str) -> None:
    """Only the version changes: the file keeps its keys and its layout."""
    if not capture_request.VERSION.fullmatch(version):
        raise capture_request.RequestError(f"firefox_version {version!r} is not a release version")
    text, found = FIELD.subn(lambda m: m.group(1) + version + m.group(2), path.read_text(encoding="utf-8"))
    if found != 1:
        raise capture_request.RequestError(f"{path} has {found} firefox_version fields, not one")
    path.write_bytes(text.encode("utf-8"))


def main(argv: Optional[List[str]] = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(prog="port_release.py")
    parser.add_argument("--released", action="store_true")
    parser.add_argument("--captures", metavar="VERSION")
    parser.add_argument("--geometry", action="store_true")
    parser.add_argument("--gfx", action="store_true")
    args = parser.parse_args(argv)
    if args.captures is None:
        print(released(root) if args.released else served(root))
        return 0
    paths = [root / REQUEST] + ([root / GEOMETRY] if args.geometry else []) + ([root / GFX] if args.gfx else [])
    for path in paths:
        write_request(path, args.captures)
        print(f"{path.relative_to(root).as_posix()}: {args.captures}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
