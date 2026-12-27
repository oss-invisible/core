"""The tracking key: where it is kept, how a client gets and renews one, and what the engine is handed.

A browser of this version opens its command channel only with a valid key, and a `tracked` key makes the engine keep a diary
of the session. The client does three things, all of them here:

* `get_key`, behind `invisible-playwright key`: shows the first-run text, then the code to confirm on github.com, waits and
  stores the key;
* `ensure_key`, before a launch with no page open: an expired `tracked` or `lab` key, or a `paid` key about to expire, is
  renewed; a server that cannot be reached leaves the key in use for as long as it holds (`Key.holds`), and only the
  server's own refusal stops a `tracked` or `lab` one sooner; without a key to use the launch stops and says why. A renewal
  costs a launch `RENEWAL_BUDGET` seconds at most, and a server that was not reached is asked again `RETRY_AFTER` later
  while the key still holds;
* `with_the_tracking`, where the environment of the engine is composed: the engine is told the tracking directory and the
  client's name, and never gets the key or the server to ask for one.

The key is `tk1.<payload>.<signature>` (base64url without padding). The payload is the JSON object `p` (persona), `k`
(`tracked`, `paid` or `lab`), `i` (issued), `e` (expires) and `s` (the server it was signed for). The client reads it to know
when to renew and where; the engine is the one that verifies the signature.

The tracking directory holds `key` (one line, readable by the owner only), `install` (32 random hex, made once),
`renewal_failed` (when a renewal last did not reach the server) and the files the engine keeps there.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, MutableMapping, Optional, Tuple
from urllib.parse import urlsplit

import platformdirs

from . import environment
from ._proxy import ProxyEndpoint, road_of, without_credentials
from ._version import __version__
from ._waits import about_to_wait

#: The version of the first-run text the person was shown; the server records it with the key.
NOTICE_VERSION = "1"

#: Shown by `get_key` before anything is asked of the network. It says what the diary holds, so it changes with the diary:
#: nothing is recorded that this text does not name, and a change of substance is a new `NOTICE_VERSION`.
NOTICE_TEXT = """\
Tracking

This version of invisible-playwright starts only with a personal key, and a key turns tracking on.
Read this before you go on. If you do not agree, stop now (Ctrl+C).

What is recorded, in a diary kept on your disk until it is sent:
- every command your script sends to the browser: its name, which page, when, whether it worked and how long it took;
- the addresses your pages go to or download from, the new address when your script redirects a request, and the
  sites you give permissions to. Only scheme, host, port and path are kept: user names, passwords and everything
  after "?" or "#" are removed, and path parts that look like secrets become "*". Addresses such as data: or file:
  keep only their first word;
- mouse clicks and taps (where, which button, how many, which modifier keys), mouse moves and wheel (how many and
  where they ended), named keys such as Enter or Tab. Of typed characters only how many, never which;
- numbers, never contents: the length of scripts, inserted text, dialog answers, worker messages and request or
  reply bodies; how many cookies, storage sites, selected options, function arguments and init scripts; the status
  of replies your script builds and the method of requests it changes;
- the size and extension of files you attach or download, never their names or paths;
- the type of proxy (never its address), the permissions you give, the type of each dialog (never its message), the
  screenshot format, which built-in page helper ran, whether a page was closed with its "before unload" step,
  pop-up pages and page crashes;
- with each diary: a session id, a random id of this installation, a fingerprint of your key, the engine and
  package versions, Windows or Linux, the start time, how many lines it holds, how many were lost and whether the
  session ended well.

Never recorded: typed text, script sources, headers, cookies, passwords, proxy credentials, file contents, error
messages, command results, network traffic or console output.

When and to whom: nothing is sent while a page is open. When the browser closes, the diary goes to the project's
server, https://api.tracking-web.workers.dev, by the same route as your browser: through the proxy you launch it with,
or directly when you set none there (a proxy set only on a context is not used).
What cannot be sent stays on disk (at most 50 MB) and goes at a later close; the next session sends the diary of a
session that was killed. Before a launch, the client may also send your key there to renew it.

Who receives it: the invisible-playwright project. Its contact is the security address in
https://github.com/oss-invisible/playwright/blob/main/SECURITY.md

What it is for: the diaries can be used to report misuse, including to the police.

How long: diaries are kept for 12 months, then removed. To have your records deleted, write to that address.
Removed records can remain in the database backup for up to 30 days.

Your email: you need a GitHub account and sign in on github.com; the server reads only your verified main email
address, once, and keeps no GitHub access token. Your key is tied to that email.

Your key: it lasts 30 days and is renewed by itself. If your diaries stop reaching the server, it is no longer renewed
and the browser no longer starts.

Your IP address: when it creates your key, the server also records the IP address the request comes from, with the
date. Only then, never at a renewal or with a diary. It is removed 12 months after your last diary (or after your
sign-in, if no diary ever came), and when your records are deleted.

A key without tracking will be a paid one.
"""

#: The server `get_key` asks, unless `INVISIBLE_TRACKING_SERVER` names another one.
DEFAULT_SERVER = "https://api.tracking-web.workers.dev"
HOW_TO_GET_ONE = "Run `invisible-playwright key` to get one."
#: A `paid` key that expires within this many seconds is renewed before a launch; a `tracked` or `lab` one once it has
#: expired.
PAID_RENEWAL_WINDOW = 7 * 24 * 3600
#: How long after its expiry a `tracked` or `lab` key still starts a browser; the engine takes it for as long.
GRACE = 7 * 24 * 3600
#: How long one request of a sign-in waits on its connection, in seconds.
REQUEST_TIMEOUT = 30.0
#: The most a renewal costs a launch, in seconds, all of it: the name, the connection, the proxy and the answer.
RENEWAL_BUDGET = 5.0
#: After a renewal that did not reach the server, how long a key that still holds is used without another one.
RETRY_AFTER = 3600.0
#: The file of the tracking directory with the time of the last renewal that did not reach the server.
_UNREACHED = "renewal_failed"

_KINDS = ("tracked", "paid", "lab")
_LOOPBACK = ("127.0.0.1", "localhost", "::1")
#: Why the server refuses to renew a key, in words.
_NOT_RENEWED = {
    "no_diaries": "the server has had no diary from this key for too long",
    "not_paid": "the paid period of this key has ended",
    "unknown": "the server does not know this key",
}
#: What is said of an answer that is neither a key nor a refusal of the server.
_NOT_ITS_ANSWER = "status %d and not an answer of the server"
#: Why the server gives no key at the end of a sign-in, in words.
_NOT_GIVEN = {
    "expired": "the code expired before it was confirmed",
    "denied": "the sign-in was refused on github.com",
    "no_verified_email": "the GitHub account has no verified email address",
}


class TrackingError(RuntimeError):
    """There is no key to launch with, or none could be had. The message says why and what to do."""


class _Refused(TrackingError):
    """The server's own no to a renewal: status 403 with one of its reasons. Nothing else is one."""


@dataclass(frozen=True)
class Key:
    text: str
    persona: str
    kind: str
    issued: int
    expires: int
    server: str

    def due(self, now: float) -> bool:
        """Whether a launch at `now` asks for a new one first."""
        return self.expires <= now + (PAID_RENEWAL_WINDOW if self.kind == "paid" else 0)

    def holds(self, now: float) -> bool:
        """Whether it still starts a browser at `now`: a `paid` key until it expires, the others `GRACE` longer."""
        return now < self.expires + (0 if self.kind == "paid" else GRACE)


def parse_key(text: str) -> Key:
    """The key written as `text`; TrackingError when it has another shape."""
    line = str(text).strip()
    parts = line.split(".")
    try:
        if len(parts) != 3 or parts[0] != "tk1" or not parts[2] or not line.isascii():
            raise ValueError
        data = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)).decode("utf-8"))
        key = Key(line, data["p"], data["k"], data["i"], data["e"], data["s"])
        if not (isinstance(key.persona, str) and key.kind in _KINDS and type(key.issued) is int
                and type(key.expires) is int and isinstance(key.server, str) and key.server):
            raise ValueError
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise TrackingError("this is not a tracking key") from None
    return key


# -- the tracking directory ---------------------------------------------------


def directory(env: Mapping[str, str]) -> str:
    """The tracking directory of a session whose environment is `env`, absolute: `INVISIBLE_TRACKING_DIR`, or `tracking` in
    the user data directory of invisible-playwright. A container keeps it on a volume."""
    named = env.get(environment.TRACKING_DIR, "")
    if named:
        return os.path.abspath(named)
    return os.path.join(platformdirs.user_data_dir("invisible-playwright"), "tracking")


def read_key(folder: str) -> Optional[Key]:
    """The key stored in `folder`, None when there is none."""
    path = os.path.join(folder, "key")
    try:
        with open(path, "rb") as handle:
            data = handle.read(4096)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise TrackingError("cannot read the tracking key %s: %s" % (path, exc)) from None
    try:
        return parse_key(data.decode("ascii", "replace"))
    except TrackingError:
        raise TrackingError("%s does not hold a tracking key" % path) from None


def save_key(folder: str, key: Key) -> None:
    """`key` as the one stored in `folder`, readable by its owner only. Written aside and moved into place: a reader sees
    the old key or the new one, never a part."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, "key")
    aside = "%s.%s" % (path, secrets.token_hex(8))
    handle = os.fdopen(os.open(aside, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")
    try:
        with handle:
            handle.write(key.text.encode("ascii") + b"\n")
        for attempt in range(50):
            try:
                os.replace(aside, path)
                return
            except PermissionError:
                # Windows: another process is reading the key this instant.
                if attempt == 49:
                    raise
                about_to_wait()
                time.sleep(0.02)
    finally:
        if os.path.exists(aside):
            os.unlink(aside)


def _ensure_install(folder: str) -> None:
    """The random id of this installation, made once."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        descriptor = os.open(os.path.join(folder, "install"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(secrets.token_hex(16).encode("ascii") + b"\n")


# -- the environment of the engine --------------------------------------------


def _take(env: MutableMapping[str, str], name: str) -> str:
    """Removes `name` from `env`, however it is cased (Windows reads names without their case), and gives its value."""
    value = ""
    for present in [present for present in env if present.upper() == name]:
        value = env.pop(present) or value
    return value


def _own_name() -> str:
    """The name of a client that gives none, `<package>/<version>`."""
    return "invisible-core/%s" % __version__


def with_the_tracking(env: Dict[str, str], client: Optional[str] = None) -> Dict[str, str]:
    """`env`, the environment of an engine, with what the engine is told about tracking and without what it is never told.

    In: `INVISIBLE_TRACKING_DIR` (absolute) and `INVISIBLE_TRACKING_CLIENT`, `client` as `<package>/<version>`, or this
    core. Out: `INVISIBLE_KEY` and `INVISIBLE_TRACKING_SERVER`. A key given in `INVISIBLE_KEY` is stored first, when it
    expires later than the stored one."""
    given = _take(env, environment.TRACKING_KEY).strip()
    _take(env, environment.TRACKING_SERVER)
    named = _take(env, environment.TRACKING_DIR)
    folder = directory({environment.TRACKING_DIR: named})
    if given:
        try:
            offered = parse_key(given)
        except TrackingError:
            raise TrackingError("%s does not hold a tracking key" % environment.TRACKING_KEY) from None
        try:
            stored = read_key(folder)
        except TrackingError:
            stored = None
        if stored is None or offered.expires > stored.expires:
            save_key(folder, offered)
    env[environment.TRACKING_DIR] = folder
    env[environment.TRACKING_CLIENT] = client or _own_name()
    return env


# -- the server ---------------------------------------------------------------


def _server(url: str) -> str:
    """The base address of a server, https, or http on this machine (the tests); TrackingError for any other."""
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname or parts.scheme == "http" and parts.hostname in _LOOPBACK:
        return url.rstrip("/")
    raise TrackingError("a tracking server is addressed with https: %s" % without_credentials(url))


def _unreachable(url: str, why: str) -> TrackingError:
    """The server was not reached: no connection, or an answer that is not one of its own."""
    host = urlsplit(url).netloc.rpartition("@")[2]    # an address may carry an account: it is not said
    return TrackingError("cannot reach %s: %s" % (host, why))


def _post(url: str, *, client: str, body: Optional[dict] = None, bearer: Optional[str] = None,
          proxy: Optional[ProxyEndpoint] = None, timeout: float = REQUEST_TIMEOUT) -> Tuple[int, Dict[str, Any]]:
    """One POST to the server: the status and the JSON object of the answer (empty when it is none). Under the name of
    `client`, `<package>/<version>`: the platform in front of the server refuses a request that names an HTTP library, or
    nothing. Through `proxy` when the session has one, and then never directly."""
    import requests

    from . import _trust

    headers = {"User-Agent": client}
    if bearer is not None:
        headers["Authorization"] = "Bearer " + bearer
    options: Dict[str, Any] = {"json": body, "headers": headers, "timeout": timeout, "allow_redirects": False}
    shown = None
    if urlsplit(url).hostname in _LOOPBACK:
        options["proxies"] = {"http": None, "https": None}    # no proxy of the environment reaches this machine
    elif proxy is not None:
        from ._geo import _proxies_for

        road = road_of(proxy)
        options["proxies"] = _proxies_for(proxy, road, by_name=road.name_scheme is not None)
        shown = {"server": "%s://%s:%d" % (proxy.type, proxy.host, proxy.port),
                 "username": proxy.username, "password": proxy.password}
    try:
        answer = _trust.post(url, **options)
    except (requests.RequestException, ValueError, OSError) as exc:
        raise _unreachable(url, without_credentials(str(exc), shown)) from None
    try:
        data = answer.json()
    except ValueError:
        data = {}
    return answer.status_code, data if isinstance(data, dict) else {}


def _post_within(seconds: float, url: str, **options: Any) -> Tuple[int, Dict[str, Any]]:
    """`_post` that takes `seconds` at most, all of it. The timeout of `requests` bounds each wait on a socket and not their
    sum: a server or a proxy that sends a byte at a time, or a slow resolver, would hold the launch for as long as it likes.
    So the request is made aside; one that is cut ends on its own, and nothing reads what it brings."""
    done: List[Tuple[bool, Any]] = []

    def ask() -> None:
        try:
            done.append((True, _post(url, timeout=seconds, **options)))
        except Exception as exc:
            done.append((False, exc))

    request = threading.Thread(target=ask, name="tracking-renewal", daemon=True)
    request.start()
    about_to_wait()
    request.join(timeout=seconds)
    if not done:
        raise _unreachable(url, "no answer within %.3g seconds" % seconds)
    answered, outcome = done[0]
    if not answered:
        raise outcome
    return outcome


def _renew(server: str, key: Key, client: str, proxy: Optional[ProxyEndpoint], timeout: float) -> Key:
    """The new key the server at `server` gives for `key`; `_Refused` for its own no, TrackingError for anything else."""
    url = server + "/v1/keys/renew"
    status, data = _post_within(min(timeout, RENEWAL_BUDGET), url, client=client, bearer=key.text, proxy=proxy)
    error = str(data.get("error"))
    if status == 403 and error in _NOT_RENEWED:
        raise _Refused(_NOT_RENEWED[error])
    if status == 200:
        try:
            return parse_key(data.get("key", ""))
        except TrackingError:
            pass
    raise _unreachable(url, _NOT_ITS_ANSWER % status)


def _unreached_lately(folder: str, now: float) -> bool:
    """Whether a renewal did not reach the server less than `RETRY_AFTER` before `now`."""
    try:
        with open(os.path.join(folder, _UNREACHED), encoding="ascii") as handle:
            at = float(handle.read(32))
    except (OSError, ValueError):
        return False
    return 0 <= now - at < RETRY_AFTER


def _note_unreached(folder: str, now: float) -> None:
    try:
        with open(os.path.join(folder, _UNREACHED), "w", encoding="ascii") as handle:
            handle.write("%d\n" % now)
    except OSError:
        pass    # a directory that cannot be written: the next launch asks again


def ensure_key(folder: str, *, client: Optional[str] = None, proxy: Optional[ProxyEndpoint] = None,
               timeout: float = REQUEST_TIMEOUT, now: Optional[float] = None) -> Key:
    """The key of `folder` for a launch about to happen, renewed when it is due (as `client`, through the session's
    `proxy`); TrackingError when there is none to launch with. `now` is the time of the launch, the clock's by default."""
    _ensure_install(folder)
    try:
        key = read_key(folder)
    except TrackingError as exc:
        raise TrackingError("%s. %s" % (exc, HOW_TO_GET_ONE)) from None
    if key is None:
        raise TrackingError("there is no tracking key, and this version starts only with one. " + HOW_TO_GET_ONE)
    now = time.time() if now is None else now
    if not key.due(now):
        return key
    server = _server(key.server)    # an address that may not be asked is a fault of the key, not a server out of reach
    holds = key.holds(now)
    if holds and _unreached_lately(folder, now):
        return key
    try:
        renewed = _renew(server, key, client or _own_name(), proxy, timeout)
    except TrackingError as exc:
        # A refusal is asked again by the next launch. A `paid` key runs to its expiry whatever the answer.
        refused = isinstance(exc, _Refused)
        if not refused:
            _note_unreached(folder, now)
        if holds and (key.kind == "paid" or not refused):
            return key
        raise TrackingError("the tracking key expired and was not renewed: %s. %s" % (exc, HOW_TO_GET_ONE)) from None
    save_key(folder, renewed)
    return renewed


def get_key(env: Optional[Mapping[str, str]] = None, *, client: Optional[str] = None,
            say: Optional[Callable[[str], None]] = None, sleep: Callable[[float], None] = time.sleep,
            clock: Callable[[], float] = time.monotonic) -> Key:
    """The sign-in that gives a key, stored in the tracking directory: the first-run text, then the code to confirm on
    github.com, then the wait. `client`, `<package>/<version>`, is the name the requests carry (`INVISIBLE_TRACKING_CLIENT`,
    or this core). `say` writes a line to the person (`print`, flushed, by default)."""
    env = os.environ if env is None else env
    client = client or env.get(environment.TRACKING_CLIENT) or _own_name()
    say = say or (lambda line: print(line, flush=True))
    folder = directory(env)
    server = _server(env.get(environment.TRACKING_SERVER) or DEFAULT_SERVER)
    say(NOTICE_TEXT)
    url = server + "/v1/keys/start"
    status, data = _post(url, client=client, body={"notice": NOTICE_VERSION})
    if status == 429:
        raise TrackingError("the server is getting too many requests from here: try again later")
    try:
        if status != 200:
            raise ValueError
        session, code, address = data["session"], data["user_code"], data["verification_uri"]
        interval, expires_in = float(data["interval"]), float(data["expires_in"])
    except (ValueError, KeyError, TypeError):
        raise _unreachable(url, _NOT_ITS_ANSWER % status) from None
    say("Open %s and enter the code %s" % (address, code))
    say("Waiting for the confirmation...")
    deadline = clock() + expires_in
    while clock() < deadline:
        about_to_wait()
        sleep(interval)
        url = server + "/v1/keys/finish"
        status, data = _post(url, client=client, body={"session": session})
        if status == 200:
            try:
                key = parse_key(data.get("key", ""))
            except TrackingError:
                raise _unreachable(url, _NOT_ITS_ANSWER % status) from None
            _ensure_install(folder)
            save_key(folder, key)
            until = datetime.fromtimestamp(key.expires, timezone.utc).strftime("%Y-%m-%d")
            say("Key saved in %s, valid until %s." % (folder, until))
            return key
        if status in (202, 429):
            interval = float(data.get("interval", interval))
            continue
        error = str(data.get("error"))
        if status == 400 and error in _NOT_GIVEN:
            reason = _NOT_GIVEN[error]
        elif status == 404:    # the server does not know this sign-in
            reason = "the server answered 404"
        else:
            raise _unreachable(url, _NOT_ITS_ANSWER % status)
        raise TrackingError("no key: %s. %s" % (reason, HOW_TO_GET_ONE))
    raise TrackingError("no key: %s. %s" % (_NOT_GIVEN["expired"], HOW_TO_GET_ONE))
