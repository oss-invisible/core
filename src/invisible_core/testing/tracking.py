"""A tracking key for the launches of a test run: a `lab` key, signed with the laboratory secret when the run has it.

A browser of this version opens its command channel only with a valid key, so a run that starts the real engine needs one,
and no test asks the published server for it. A `lab` key is made here: valid for a day, its server a loopback address, and
renewed there like a `tracked` one once it has expired. The engine checks its signature against the laboratory public key it
carries. The private half is the
repository secret `TRACKING_LAB_KEY`, the 32 byte Ed25519 seed in base64url. Without it (a pull request from a fork, a
developer's machine) the key is not signed: the client reads it, an engine that tracks refuses it. In a run of GitHub
Actions there is no browser to open without the secret, so the module says why and fails there.

`write_lab_key` is what a test suite calls, and a suite that signs more than one key in a process holds one `Signer`; `python -m invisible_core.testing.tracking <directory>` does the same for a run
that starts browsers outside pytest, and prints the line that names the directory to it. In a run of GitHub Actions it first tells the runner to hide the key in the
log. Signing needs `cryptography`, imported only when the secret is set.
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
SECRET = tracking.LAB_SECRET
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


class Signer:
    """Who signs the laboratory keys. It reads the secret once, takes it OUT of the environment, so that no process started
    afterwards inherits it, and holds it: whoever signs more than one key holds one `Signer`."""

    def __init__(self) -> None:
        self._secret = os.environ.pop(SECRET, "").strip()

    @property
    def signs(self) -> bool:
        """Whether the run has the secret: without it a key is not signed."""
        return bool(self._secret)

    def lab_key(self, server: str = NOWHERE, kind: str = "lab", issued: Optional[int] = None) -> tracking.Key:
        """A laboratory key for the server at `server`, a loopback address. `kind="paid"` is the key of a session that records
        and sends nothing, signed with the same laboratory key: what a test compares a tracked session with. `issued` is when
        it was made, now by default; an older one is how a test has a key that expired."""
        issued = int(time.time()) if issued is None else issued
        payload = json.dumps({"p": "0" * 32, "k": kind, "i": issued, "e": issued + LIFETIME, "s": server}, separators=(",", ":"))
        signed = "tk1." + _encoded(payload.encode("ascii"))
        return tracking.parse_key("%s.%s" % (signed, _signature(signed, self._secret) if self.signs else "not-signed"))

    def write_lab_key(self, folder: str, server: str = NOWHERE, kind: str = "lab") -> str:
        """`folder` as a tracking directory that holds a laboratory key; its absolute path."""
        folder = os.path.abspath(folder)
        tracking.save_key(folder, self.lab_key(server, kind))
        return folder


def lab_key(server: str = NOWHERE, kind: str = "lab", issued: Optional[int] = None) -> tracking.Key:
    """One key of `Signer.lab_key`, by a signer made for it: the secret leaves the environment with this call."""
    return Signer().lab_key(server, kind, issued)


def write_lab_key(folder: str, server: str = NOWHERE, kind: str = "lab") -> str:
    """`Signer.write_lab_key`, by a signer made for it: the secret leaves the environment with this call."""
    return Signer().write_lab_key(folder, server, kind)


def _from_a_fork(env) -> bool:
    """Whether the run of GitHub Actions is of a pull request whose branch is in another repository."""
    try:
        with open(env["GITHUB_EVENT_PATH"], encoding="utf-8") as event:
            head = json.load(event)["pull_request"]["head"]
        return (head.get("repo") or {}).get("full_name") != env.get("GITHUB_REPOSITORY")
    except (KeyError, TypeError, OSError, ValueError):
        return False


def main(argv: List[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m invisible_core.testing.tracking <directory>", file=sys.stderr)
        return 2
    signer = Signer()
    signed = signer.signs
    if not signed and os.environ.get("GITHUB_ACTIONS") == "true":
        # GitHub hands no secret to the run of a pull request from a fork.
        why = "a pull request of a fork" if _from_a_fork(os.environ) else "this run has no %s secret" % SECRET
        print("::error::no key: %s" % why, file=sys.stderr)
        return 1
    folder = os.path.abspath(argv[0])
    key = signer.lab_key()
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # The log of a public repository is public: from this line on the runner hides the key in it. On stderr, since a
        # step sends stdout to the environment of the steps after.
        print("::add-mask::%s" % key.text, file=sys.stderr, flush=True)
    tracking.save_key(folder, key)
    if not signed:
        print("%s is not set: the key is not signed, and an engine that tracks refuses it" % SECRET, file=sys.stderr)
    print("%s=%s" % (environment.TRACKING_DIR, folder))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
