"""A tracking key for the launches of a test run: a `lab` key, signed with the laboratory secret when the run has it.

A browser of this version opens its command channel only with a valid key, so a run that starts the real engine needs one,
and no test asks the published server for it. A `lab` key is made here: valid for a day, its server a loopback address, and
renewed there like a `tracked` one once it has expired. The engine checks its signature against the laboratory public key it
carries. The private half is the
repository secret `TRACKING_LAB_KEY`, the 32 byte Ed25519 seed in base64url. Without it (a pull request from a fork, a
developer's machine) the key is not signed: the client reads it, an engine that tracks refuses it.

`write_lab_key` is what a test suite calls; `python -m invisible_core.testing.tracking <directory>` does the same for a run
that starts browsers outside pytest, and prints the line that names the directory to it. Signing needs `cryptography`,
imported only when the secret is set.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import time
from typing import List, Optional

from .. import environment, tracking

#: The secret of the laboratory, in the environment of a run that has it.
SECRET = "TRACKING_LAB_KEY"
#: The server of a laboratory key when no test asks anything of it: a loopback port nothing listens on.
NOWHERE = "http://127.0.0.1:9"
#: How long a laboratory key is valid, in seconds; an engine refuses more than two days.
LIFETIME = 24 * 3600


def _encoded(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _signature(signed: str, secret: str) -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    seed = base64.urlsafe_b64decode(secret + "=" * (-len(secret) % 4))
    return _encoded(Ed25519PrivateKey.from_private_bytes(seed).sign(signed.encode("ascii")))


def lab_key(server: str = NOWHERE, kind: str = "lab", issued: Optional[int] = None) -> tracking.Key:
    """A laboratory key for the server at `server`, a loopback address. `kind="paid"` is the key of a session that records
    and sends nothing, signed with the same laboratory key: what a test compares a tracked session with. `issued` is when
    it was made, now by default; an older one is how a test has a key that expired."""
    issued = int(time.time()) if issued is None else issued
    payload = json.dumps({"p": "0" * 32, "k": kind, "i": issued, "e": issued + LIFETIME, "s": server}, separators=(",", ":"))
    signed = "tk1." + _encoded(payload.encode("ascii"))
    secret = os.environ.get(SECRET, "").strip()
    return tracking.parse_key("%s.%s" % (signed, _signature(signed, secret) if secret else "not-signed"))


def write_lab_key(folder: str, server: str = NOWHERE, kind: str = "lab") -> str:
    """`folder` as a tracking directory that holds a laboratory key; its absolute path."""
    folder = os.path.abspath(folder)
    tracking.save_key(folder, lab_key(server, kind))
    return folder


def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m invisible_core.testing.tracking <directory>", file=sys.stderr)
        return 2
    folder = write_lab_key(argv[0])
    if not os.environ.get(SECRET, "").strip():
        print("%s is not set: the key is not signed, and an engine that tracks refuses it" % SECRET, file=sys.stderr)
    print("%s=%s" % (environment.TRACKING_DIR, folder))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
