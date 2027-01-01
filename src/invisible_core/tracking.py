"""The tracking key: where it is kept, how a client gets and renews one, and what the engine is handed.

A browser of this version opens its command channel only with a valid key, and a `tracked` key makes the engine keep a diary
of the session. The client does three things, all of them here:

* `get_key`, behind `invisible-core key` and each package's `key` command: shows the first-run text, then the code to
  confirm on github.com, waits and stores the key;
* `ensure_key`, before a launch with no page open: an expired `tracked` or `lab` key, or a `paid` key about to expire, is
  renewed; a server that cannot be reached leaves the key in use for as long as it holds (`Key.holds`), and only the
  server's own refusal stops a `tracked` or `lab` one sooner; without a key to use the launch stops and says why. A renewal
  costs a launch `RENEWAL_BUDGET` seconds at most, and a server that was not reached is asked again `RETRY_AFTER` later
  while the key still holds. Before it stops on `no_diaries` with sealed diaries on the disk, it sends them itself, as the
  engine does, and goes on with the key the server answers them with;
* `with_the_tracking`, where the environment of the engine is composed: the engine is told the tracking directory and the
  client's name, and never gets the key or the server to ask for one.

The key is `tk1.<payload>.<signature>` (base64url without padding). The payload is the JSON object `p` (persona), `k`
(`tracked`, `paid` or `lab`), `i` (issued), `e` (expires) and `s` (the server it was signed for). The client reads it to know
when to renew and where; the engine is the one that verifies the signature.

The tracking directory holds `key` (one line, readable by the owner only), `install` (32 random hex, made once),
`renewal_failed` (when a renewal last did not reach the server) and the files the engine keeps there, among them each
sealed diary: `<id>.gz` with its line `<id>.meta`. A directory that cannot be written is a `TrackingError`, but for the default
one: it is then replaced by one under the system's temporary directory (`directory`).
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, MutableMapping, Optional, Tuple
from urllib.parse import urlsplit

import platformdirs

from . import environment
from ._cached_asset import temporary_state, writable_root
from ._proxy import ProxyEndpoint, road_of, without_credentials
from ._user_dirs import make_user_dir
from ._version import __version__
from ._waits import about_to_wait

#: The version of the first-run text the person was shown; the server records it with the key.
NOTICE_VERSION = "1"

#: Shown by `get_key` before anything is asked of the network, with the name of the package that asks in place of
#: `{package}` (`_notice`). It says what the diary holds, so it changes with the diary: nothing is recorded that this text
#: does not name, and a change of substance is a new `NOTICE_VERSION`.
NOTICE_TEXT = """\
Tracking

With this version of {package}, the browser takes commands only with a personal key, and a key turns tracking on.
Read this before you go on. If you do not agree, stop now (Ctrl+C).
If you stop before you confirm the sign-in, no key is made, and without a key the launch stops.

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

Never recorded: typed text, script sources, headers, cookies, passwords,
proxy credentials, file contents, error messages, command results, network traffic or console output.

When and to whom: nothing is sent while a page is open. When the browser closes, the diary goes to the project's
server, https://api.tracking-web.workers.dev, by the same route as your browser: through the proxy you launch it with,
or directly when you set none there (a proxy set only on a context is not used).
What cannot be sent stays on disk (at most 50 MB) and goes at a later close; the next session sends the diary of a
session that was killed. Before a launch, the client may also send your key there to renew it, and diaries still
waiting on your disk.

Who receives it: the invisible-playwright project. Its contact is the security address in
https://github.com/oss-invisible/playwright/blob/main/SECURITY.md

What it is for: the diaries can be used to report misuse, including to the police.

Where and how long: diaries are stored in the European Union, on Cloudflare, for 12 months, then removed. To have
your records deleted, write to that address from the email of your GitHub account.
Removed records can remain in the database backup for up to 30 days.

Your email: you need a GitHub account and sign in on github.com; the server reads only your verified main email
address, once, and keeps no GitHub access token. Your key is tied to that email.

Your key: it lasts 30 days and is renewed by itself. If your diaries stop reaching the server, it is no longer renewed
and launches stop.

Your IP address: when it creates your key, the server also records the IP address the request comes from, with the
date. Only then, never at a renewal or with a diary. It is removed 12 months after your last diary (or after your
sign-in, if no diary ever came), and when your records are deleted.

A key without tracking will be a paid one.
"""

#: The server `get_key` asks, unless `INVISIBLE_TRACKING_SERVER` names another one.
DEFAULT_SERVER = "https://api.tracking-web.workers.dev"
#: The secret of the laboratory in the environment of a test run (`testing.tracking`), never given to the engine.
LAB_SECRET = "TRACKING_LAB_KEY"
#: The packages with a `key` command of their own; a client not named here is told the core's, which every one of them
#: has installed.
_KEY_COMMANDS = {
    "invisible-playwright": "`invisible-playwright key`",
    "invisible-playwright-mcp": "`invisible-playwright-mcp key` (with uvx, `uvx invisible-playwright-mcp key`)",
    "invisible-selenium": "`invisible-selenium key`",
    "invisible-puppeteer": "`invisible-puppeteer key`",
}
_CORE_KEY_COMMAND = "`python -m invisible_core key`"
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
#: The most the sending of the waiting diaries costs a launch, in seconds, all of them.
SEND_BUDGET = 60.0
#: A sealed diary among the files of the tracking directory, and the two sorts of field of the line beside it.
_DIARY = re.compile(r"[0-9a-f]{32}\.gz")
_HASH = re.compile(r"[0-9a-f]{64}")
_COUNT = re.compile(r"[0-9]{1,18}")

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
    """The server's own no to a renewal: status 403 with one of its reasons, `reason`. Nothing else is one."""

    def __init__(self, reason: str) -> None:
        super().__init__(_NOT_RENEWED[reason])
        self.reason = reason


@dataclass(frozen=True)
class Key:
    #: The secret itself: never in the repr of a key, so no message and no log that holds a key holds its text.
    text: str = field(repr=False)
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
    the user data directory of invisible-playwright. A container keeps it on a volume.

    Where that second one cannot be written (a home that only reads), it is the directory of the same name under the
    system's temporary one, as for every cache of the package (`writable_root`), and the key the first one holds is copied
    there. Where there is no second one to name (a user with no HOME and no line in the password file, as a container run
    under a number), it is that temporary one too, so the launch reaches the browser, which says about the missing home
    what the official one says. A directory named by `INVISIBLE_TRACKING_DIR` is never replaced."""
    named = env.get(environment.TRACKING_DIR, "")
    if named:
        return os.path.abspath(named)
    try:
        usual = os.path.join(platformdirs.user_data_dir("invisible-playwright"), "tracking")
    except RuntimeError:    # no home to resolve it from
        with _writing(tempfile.gettempdir()):
            return str(temporary_state("tracking"))
    with contextlib.suppress(OSError):
        make_user_dir(usual, parents=True, exist_ok=True)    # its owner's only, before `writable_root` would make it
    with _writing(usual):
        found = writable_root(Path(usual))
    if found == Path(usual):
        return usual
    try:
        held = read_key(usual)
    except TrackingError:
        held = None    # what cannot be read gives nothing: the launch asks for a key as it does without one
    if held is not None:
        _keep_the_later(str(found), held)
    return str(found)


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


@contextlib.contextmanager
def _writing(folder: str) -> Iterator[None]:
    """Writes in the tracking directory: one the system refuses is a TrackingError that names the directory."""
    try:
        yield
    except OSError as exc:
        raise TrackingError("cannot write the tracking directory %s: %s. Set %s to a folder you can write."
                            % (folder, exc.strerror or exc, environment.TRACKING_DIR)) from None


def _replace(path: str, data: bytes) -> None:
    """`data` as the file `path`, readable by its owner only. Written aside and moved into place: a reader sees the old
    file or the new one, never a part."""
    aside = "%s.%s.tmp" % (path, secrets.token_hex(8))
    handle = os.fdopen(os.open(aside, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb")
    try:
        with handle:
            handle.write(data)
        for attempt in range(50):
            try:
                os.replace(aside, path)
                return
            except PermissionError:
                # Windows: another process is reading the file this instant.
                if attempt == 49:
                    raise
                about_to_wait()
                time.sleep(0.02)
    finally:
        if os.path.exists(aside):
            os.unlink(aside)


def save_key(folder: str, key: Key) -> None:
    """`key` as the one stored in `folder`."""
    with _writing(folder):
        make_user_dir(folder, parents=True, exist_ok=True)
        _replace(os.path.join(folder, "key"), key.text.encode("ascii") + b"\n")


def _save_renewed(folder: str, renewed: Key, now: float) -> None:
    """`renewed`, a key the server just gave, stored; TrackingError when it is over already by the clock of this
    computer, which is then ahead: the server gives a key for the days to come."""
    if not renewed.holds(now):
        raise TrackingError(
            "the clock of this computer is %d days ahead: set it right. By that clock the new tracking key the server "
            "gave is over already, so it was not saved" % ((now - renewed.issued) // 86400))
    save_key(folder, renewed)


def _keep_the_later(folder: str, offered: Key) -> None:
    """`offered` stored in `folder`, unless the key there expires as late or later."""
    try:
        stored = read_key(folder)
    except TrackingError:
        stored = None
    if stored is None or offered.expires > stored.expires:
        save_key(folder, offered)


def _ensure_install(folder: str) -> None:
    """The random id of this installation, made once."""
    with _writing(folder):
        make_user_dir(folder, parents=True, exist_ok=True)
        try:
            descriptor = os.open(os.path.join(folder, "install"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(secrets.token_hex(16).encode("ascii") + b"\n")


def _check_writable(folder: str) -> None:
    """A file made and removed. A directory that only reads passes every other step of a launch, and the engine then
    exits instead of opening its channel."""
    probe = os.path.join(folder, secrets.token_hex(16) + ".tmp")    # a name the engine clears if it is left
    with _writing(folder):
        os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        os.unlink(probe)
    except OSError:
        pass    # held by something that reads every new file: it was written, which is what was asked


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


def _package_of(client: str) -> str:
    return client.partition("/")[0]


def _how_to_get_one(client: str) -> str:
    """The sentence that sends a person to the `key` command of the package that speaks, `client` being
    `<package>/<version>`: never to a command they may not have."""
    return "Run %s to get one." % _KEY_COMMANDS.get(_package_of(client), _CORE_KEY_COMMAND)


def _notice(client: str) -> str:
    """The first-run text, naming the package that speaks."""
    return NOTICE_TEXT.replace("{package}", _package_of(client))


def with_the_tracking(env: Dict[str, str], client: Optional[str] = None) -> Dict[str, str]:
    """`env`, the environment of an engine, with what the engine is told about tracking and without what it is never told.

    In: `INVISIBLE_TRACKING_DIR` (absolute) and `INVISIBLE_TRACKING_CLIENT`, `client` as `<package>/<version>`, or this
    core. Out: `INVISIBLE_KEY`, `INVISIBLE_TRACKING_SERVER` and `LAB_SECRET`: the engine uses none of them, and a crash
    file of the engine can hold its environment. A key given in `INVISIBLE_KEY` is stored first, when it expires later
    than the stored one."""
    given = _take(env, environment.TRACKING_KEY).strip()
    _take(env, environment.TRACKING_SERVER)
    _take(env, LAB_SECRET)
    named = _take(env, environment.TRACKING_DIR)
    folder = directory({environment.TRACKING_DIR: named})
    if given:
        try:
            offered = parse_key(given)
        except TrackingError:
            raise TrackingError("%s does not hold a tracking key: unset it, or set it to the whole key. %s"
                                % (environment.TRACKING_KEY, _how_to_get_one(client or _own_name()))) from None
        _keep_the_later(folder, offered)
    env[environment.TRACKING_DIR] = folder
    env[environment.TRACKING_CLIENT] = client or _own_name()
    return env


# -- the server ---------------------------------------------------------------


def _server(url: str) -> str:
    """The base address of a server, https, or http on this machine (the tests); TrackingError for any other."""
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname or parts.scheme == "http" and parts.hostname in _LOOPBACK:
        return url.rstrip("/")
    raise TrackingError("a tracking server is addressed with https: %s. Unset %s, then get a new key."
                        % (without_credentials(url), environment.TRACKING_SERVER))


def _unreachable(url: str, why: str) -> TrackingError:
    """The server was not reached: no connection, or an answer that is not one of its own."""
    host = urlsplit(url).netloc.rpartition("@")[2]    # an address may carry an account: it is not said
    return TrackingError("cannot reach %s: %s" % (host, why))


def _post(url: str, *, client: str, body: Optional[dict] = None, bearer: Optional[str] = None,
          proxy: Optional[ProxyEndpoint] = None, timeout: float = REQUEST_TIMEOUT, content: Optional[bytes] = None,
          more: Optional[Mapping[str, str]] = None) -> Tuple[int, Dict[str, Any]]:
    """One POST to the server: the status and the JSON object of the answer (empty when it is none). Under the name of
    `client`, `<package>/<version>`: the platform in front of the server refuses a request that names an HTTP library, or
    nothing. Through `proxy` when the session has one, and then never directly. `body` goes as JSON; `content` as it is,
    with the headers of `more`."""
    import requests

    from . import _trust

    headers = {**(more or {}), "User-Agent": client}
    if bearer is not None:
        headers["Authorization"] = "Bearer " + bearer
    options: Dict[str, Any] = {"json": body, "headers": headers, "timeout": timeout, "allow_redirects": False}
    if content is not None:
        options["data"] = content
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

    request = threading.Thread(target=ask, name="tracking-request", daemon=True)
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
        raise _Refused(error)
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


# -- the diaries that wait ----------------------------------------------------


def _read_meta(path: str) -> Optional[List[str]]:
    """The five fields of the line beside a sealed diary, `<number> <previous> <bad> <lines> <tries>` (PROTOCOL.md 9);
    None for a file that is gone or has another shape."""
    try:
        with open(path, "rb") as handle:
            fields = handle.read(256).decode("ascii").partition("\n")[0].rstrip("\r").split(" ")
    except (OSError, UnicodeDecodeError):
        return None
    if len(fields) != 5 or not _HASH.fullmatch(fields[1]):
        return None
    return fields if all(_COUNT.fullmatch(fields[at]) for at in (0, 2, 3, 4)) else None


def _sealed(folder: str) -> List[str]:
    """The sealed diaries of `folder`, as paths without their ending, in the order they are sent in: fewer requests
    started first, the older first among equals."""
    waiting = []
    for name in os.listdir(folder):
        if _DIARY.fullmatch(name):
            stem = os.path.join(folder, name[:-3])
            fields = _read_meta(stem + ".meta")
            if fields is not None:
                waiting.append((int(fields[4]), int(fields[0]), stem))
    return [stem for _, _, stem in sorted(waiting)]


if os.name == "nt":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class _Overlapped(ctypes.Structure):
        """The OVERLAPPED of `LockFileEx`: here it says where the locked byte is."""
        _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", wintypes.DWORD),
                    ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]


def _lock_far_byte(descriptor: int) -> None:
    """Windows: the lock of the engine on a diary, one byte far past its end, so that a reader is not stopped."""
    lock = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
    lock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                     ctypes.POINTER(_Overlapped)]
    lock.restype = wintypes.BOOL
    place = _Overlapped(0, 0, 0xFFFFFFFE, 0x7FFFFFFF, None)
    # LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY, one byte
    if not lock(msvcrt.get_osfhandle(descriptor), 0x2 | 0x1, 0, 1, 0, ctypes.byref(place)):
        raise ctypes.WinError(ctypes.get_last_error())


def _lock_diary(path: str) -> Optional[int]:
    """The sealed diary `path` open and locked as the engine locks it before it sends, so that one process at a time
    sends a diary; None when it is gone or another holds it. Closing the descriptor lets the lock go."""
    try:
        descriptor = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        if os.name == "nt":
            _lock_far_byte(descriptor)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        return None
    return descriptor


def _keep_brought_key(folder: str, sent: Key, offered: Any, now: float) -> None:
    """The key an answer to a diary brought, stored when the file still holds the key the diary went with: one put there
    meanwhile stays (PROTOCOL.md 9)."""
    try:
        brought = parse_key(offered)
    except TrackingError:
        return
    stored = read_key(folder)
    if stored is not None and stored.text == sent.text:
        _save_renewed(folder, brought, now)


def _send_diaries(folder: str, client: str, proxy: Optional[ProxyEndpoint], now: float) -> Tuple[int, str]:
    """Sends the sealed diaries of `folder` the way the engine does (PROTOCOL.md 9), `SEND_BUDGET` seconds at most for
    all of them: how many the server took, and why one of the others did not reach it ("" when none failed)."""
    end = time.monotonic() + SEND_BUDGET
    taken, why = 0, ""
    for stem in _sealed(folder):
        left = end - time.monotonic()
        if left <= 0:
            return taken, why or "%.3g seconds were not enough to send them all" % SEND_BUDGET
        descriptor = _lock_diary(stem + ".gz")
        if descriptor is None:
            why = why or "another process is sending them"
            continue
        try:
            fields = _read_meta(stem + ".meta")    # read under the lock: who held it before may have changed it
            key = read_key(folder)
            with open(descriptor, "rb", closefd=False) as handle:
                body = handle.read()
            if fields is None or key is None or not body:
                continue
            url = _server(key.server) + "/v1/diary"
            fields[4] = str(int(fields[4]) + 1)    # written when the request starts
            with _writing(folder):
                _replace(stem + ".meta", (" ".join(fields) + "\n").encode("ascii"))
            try:
                status, data = _post_within(
                    left, url, client=client, bearer=key.text, proxy=proxy, content=body,
                    more={"Content-Type": "application/gzip", "X-Body-SHA256": hashlib.sha256(body).hexdigest(),
                          "X-Prev-SHA256": fields[1]})
            except TrackingError as exc:
                return taken, str(exc)
        finally:
            os.close(descriptor)
        if status == 401:
            return taken, "the server refuses the key (status 401)"
        if status == 200:
            _keep_brought_key(folder, key, data.get("key"), now)
        if status not in (200, 409):
            why = why or "the server answered %d" % status
            continue
        taken += 1
        try:
            os.unlink(stem + ".gz")
            os.unlink(stem + ".meta")    # after it: a line left alone is cleared by the engine
        except OSError:
            pass    # removed or held by another: the server answers 409 if it comes again
    return taken, why


def _send_for_a_key(folder: str, key: Key, client: str, proxy: Optional[ProxyEndpoint], now: float, refusal: str) -> Key:
    """What a launch does before it stops on `no_diaries` with diaries still on this disk (PROTOCOL.md 4): it sends them,
    and goes on with the key the server answers them with. No renewal is asked again."""
    taken, why = _send_diaries(folder, client, proxy, now)
    current = read_key(folder) or key
    if not current.due(now):
        return current
    if why or not taken:
        said = "Your diaries do not reach the server: %s" % (why or "none of them could be read")
    else:
        said = "The server has your diaries now, or had them already, and gave no new key"
    raise TrackingError("the tracking key expired and was not renewed: %s. %s. %s" % (refusal, said, _how_to_get_one(client)))


def ensure_key(folder: str, *, client: Optional[str] = None, proxy: Optional[ProxyEndpoint] = None,
               timeout: float = REQUEST_TIMEOUT, now: Optional[float] = None) -> Key:
    """The key of `folder` for a launch about to happen, renewed when it is due (as `client`, through the session's
    `proxy`); TrackingError when there is none to launch with, naming the command of `client`. `now` is the time of the
    launch, the clock's by default."""
    client = client or _own_name()
    _ensure_install(folder)
    try:
        key = read_key(folder)
    except TrackingError as exc:
        raise TrackingError("%s. %s" % (exc, _how_to_get_one(client))) from None
    if key is None:
        raise TrackingError("there is no tracking key, and the browser takes commands only with one. " + _how_to_get_one(client))
    if key.kind != "paid":    # the engine of a paid key writes nothing
        _check_writable(folder)
    now = time.time() if now is None else now
    if not key.due(now):
        return key
    server = _server(key.server)    # an address that may not be asked is a fault of the key, not a server out of reach
    holds = key.holds(now)
    if holds and _unreached_lately(folder, now):
        return key
    try:
        renewed = _renew(server, key, client, proxy, timeout)
    except TrackingError as exc:
        # A refusal is asked again by the next launch. A `paid` key runs to its expiry whatever the answer.
        refused = isinstance(exc, _Refused)
        if not refused:
            _note_unreached(folder, now)
        if holds and (key.kind == "paid" or not refused):
            return key
        if refused and exc.reason == "no_diaries" and key.kind != "paid" and _sealed(folder):
            return _send_for_a_key(folder, key, client, proxy, now, str(exc))
        raise TrackingError("the tracking key expired and was not renewed: %s. %s" % (exc, _how_to_get_one(client))) from None
    _save_renewed(folder, renewed, now)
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
    say(_notice(client))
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
        raise TrackingError("no key: %s. %s" % (reason, _how_to_get_one(client)))
    raise TrackingError("no key: %s. %s" % (_NOT_GIVEN["expired"], _how_to_get_one(client)))
