"""captures/WEBGL_CAPS_REQUEST.json: what the next WebGL caps capture is of.

    {"firefox_version": "159.0", "round": 1}

The retail-webgl-caps workflow runs when a pull request or a push to main changes this file. `round` is the number of
the capture round: raising it is what makes the workflow run again.

    python scripts/retail/webgl_caps_request.py [captures/WEBGL_CAPS_REQUEST.json]    prints firefox_version=...
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture_request  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
REQUEST = REPO / "captures" / "WEBGL_CAPS_REQUEST.json"
KEYS = {"firefox_version", "round"}


class RequestError(ValueError):
    """The request file is not one the workflow can run."""


def validate(request: Any) -> Dict[str, Any]:
    """The request when it is well formed; else a RequestError naming the first thing wrong."""
    if not isinstance(request, dict):
        raise RequestError("WEBGL_CAPS_REQUEST.json must be one JSON object")
    missing, extra = KEYS - set(request), set(request) - KEYS
    if missing or extra:
        raise RequestError(f"WEBGL_CAPS_REQUEST.json keys: lacks {sorted(missing)}, unknown {sorted(extra)}")
    version = request["firefox_version"]
    if not isinstance(version, str) or not capture_request.VERSION.fullmatch(version):
        raise RequestError(f"firefox_version {version!r} is not a release version like 159.0")
    number = request["round"]
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        raise RequestError(f"round {number!r} is not a whole number from 1")
    return request


def load(path: Path = REQUEST) -> Dict[str, Any]:
    try:
        return validate(json.loads(Path(path).read_text(encoding="utf-8")))
    except json.JSONDecodeError as exc:
        raise RequestError(f"WEBGL_CAPS_REQUEST.json is not JSON: {exc}") from None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        request = load(Path(argv[0]) if argv else REQUEST)
    except (RequestError, OSError) as exc:
        print(f"WEBGL_CAPS_REQUEST.json: {exc}", file=sys.stderr)
        return 2
    print(f"firefox_version={request['firefox_version']}")
    print(f"round={request['round']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
