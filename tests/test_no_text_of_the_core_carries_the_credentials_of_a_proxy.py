"""No message, log line or repr of the core carries the credentials of a proxy, whichever way they came in: written in the URL, given
as ``username`` and ``password`` apart, percent-encoded or not. A person pastes an error into a public report, so what the core says
is what the internet reads.

The texts that can carry them are the refusals of the one reader of a proxy (`_proxy.parse_proxy`) and the whole chain a traceback
prints after them, the repr of what it reads, the detail of a failed probe of the exit, the language fallback on stderr, the error a
command of the engine comes back with (Juggler quotes the params of a command it refuses) and the browser's own output (the engine
dumps the same text there). The last check reads the sources: a new message that formats a proxy's address or password directly is
red here before any proxy is wrong enough to reach it.

A password with a raw ``/``, ``?`` or ``#`` in the URL is refused and not guessed at: the URL standard ends the authority at those
characters, so ``http://u:12/34@h:8080`` is a proxy "u" on port 12 with no credentials, and the person then reads a network error
that says nothing of their password.
"""
from __future__ import annotations

import ast
import base64
import dataclasses
import io
import json
import os
import threading
from pathlib import Path
from urllib.parse import quote

import pytest
import requests

from _exit_support import a_session_without_a_proxy
from invisible_core import _geo, _proxy, _trust
from invisible_core._exit import Exit
from invisible_core._proxy import ROADS, parse_proxy
from invisible_core.juggler import connection
from invisible_core.juggler.connection import NUL, _READY, Connection, ProcessOutput, ProtocolError

pytestmark = pytest.mark.unit

#: What no text may carry. Its two halves so that a text which carries a piece of it is caught too.
MARKS = ("Zq9", "Sekret")
PASSWORD = "Zq9/Sekret"            # needs percent-encoding in a URL
ENCODED = quote(PASSWORD, safe="")  # Zq9%2FSekret
PLAIN = "Zq9Sekret"                 # needs none

#: Addresses with a password in them, well-formed or not: whatever parse_proxy says of them, no text carries it.
ADDRESSES = [
    "http://u:%s@h:8080" % PLAIN,
    "u:%s@h:8080" % PLAIN,
    "http://u:%s@h:8080" % ENCODED,
    "socks5://u:%s@[::1]:1080" % PLAIN,
    "ftp://u:%s@h:8080" % PLAIN,
    "u:%s://x@h:8080" % PLAIN,
    "u:%s:h:8080" % PLAIN,
    "sock5://u:%s@h:8080" % PLAIN,
    "http://u:%s@h:abc" % PLAIN,
    "http://u:%s@h:99999" % PLAIN,
    "http://u:%s@:80" % PLAIN,
    "http://u:%s@" % PLAIN,
    "http://u:%s" % PLAIN,
    "u:%s" % PLAIN,
    "h:8080:u:%s" % PLAIN,
    "http://h:8080:u:%s" % PLAIN,
    "203.0.113.7:8080@u:%s" % PLAIN,
    "http://u:pa@%s@h:8080" % PLAIN,
    "http://u:1/%s@h:8080" % PLAIN,
    "http://u:1?%s@h:8080" % PLAIN,
    "http://u:1#%s@h:8080" % PLAIN,
    "http://u:%s/x@h:8080" % PLAIN,
    "http://u:%s@h:8080/path@more" % PLAIN,
    "http://u:%s@h:8080@h:abc" % PLAIN,
    "socks5://u:%s@[::1]:abc" % PLAIN,
]


def _said(exc: BaseException) -> str:
    """Everything a traceback of ``exc`` prints: it and every cause and context it shows after it."""
    out = []
    while exc is not None:
        out.append("%s\n%r" % (exc, exc))
        exc = exc.__cause__ or (None if exc.__suppress_context__ else exc.__context__)
    return "\n".join(out)


def _clean(text: str, *, marks=MARKS) -> None:
    for mark in marks:
        assert mark.lower() not in text.lower(), "a credential is in the text:\n%s" % text


@pytest.mark.parametrize("server", ADDRESSES)
def test_no_refusal_of_the_reader_of_a_proxy_and_no_repr_carries_the_password(server):
    try:
        endpoint = parse_proxy({"server": server})
    except ValueError as exc:
        _clean(_said(exc))
    else:
        _clean(repr(endpoint))
        _clean(str(endpoint))


def test_the_repr_of_an_endpoint_carries_neither_field():
    endpoint = parse_proxy({"server": "http://h:8080", "username": "Zq9-account", "password": PASSWORD})
    assert (endpoint.username, endpoint.password) == ("Zq9-account", PASSWORD)
    _clean(repr(endpoint))
    _clean("%r" % (endpoint,))
    assert "h" in repr(endpoint) and "8080" in repr(endpoint)


def test_credentials_in_both_places_are_refused_without_saying_either():
    with pytest.raises(ValueError) as caught:
        parse_proxy({"server": "http://u:%s@h:8080" % PLAIN, "username": "u", "password": PLAIN})
    _clean(_said(caught.value))
    assert "give them in one place" in str(caught.value)


@pytest.mark.parametrize("server", [
    "http://u:12/34@h:8080",
    "http://u:pa?ss@h:8080",
    "http://u:pa#ss@h:8080",
    "socks5://u/x:pw@h:1080",
    "u:12/34@h:8080",
])
def test_a_password_with_a_character_the_url_standard_ends_the_authority_at_is_refused_and_says_so(server):
    with pytest.raises(ValueError) as caught:
        parse_proxy({"server": server})
    assert ("the user name or the password has a character that must be percent-encoded (/ ? #), "
            "or pass username and password apart" in str(caught.value))
    assert "12/34" not in _said(caught.value) and "pa?ss" not in _said(caught.value) and "pa#ss" not in _said(caught.value)


def test_the_same_password_percent_encoded_or_given_apart_is_read_as_it_is():
    written = parse_proxy({"server": "http://u:%s@h:8080" % quote("pa/s?s#", safe="")})
    apart = parse_proxy({"server": "http://h:8080", "username": "u", "password": "pa/s?s#"})
    for endpoint in (written, apart):
        assert (endpoint.host, endpoint.port, endpoint.username, endpoint.password) == ("h", 8080, "u", "pa/s?s#")


@pytest.mark.parametrize("server", ["u:%s:h:8080" % PLAIN, "h:8080:u:12345", "http://u:%s:h:8080" % PLAIN])
def test_an_address_with_the_credentials_among_the_colons_is_refused_and_not_read_as_a_host(server):
    with pytest.raises(ValueError) as caught:
        parse_proxy({"server": server})
    assert "is not host:port" in str(caught.value)
    _clean(_said(caught.value), marks=MARKS + ("12345",))


def test_an_ipv6_address_is_read_with_and_without_brackets():
    for server in ("socks5://[2001:db8::1]:1080", "socks5://2001:db8::1:1080"):
        endpoint = parse_proxy({"server": server})
        assert (endpoint.host, endpoint.port) == ("2001:db8::1", 1080)


def test_an_address_after_a_path_that_holds_no_userinfo_is_still_read():
    endpoint = parse_proxy({"server": "http://u:pw@h:8080/"})
    assert (endpoint.host, endpoint.port, endpoint.username, endpoint.password) == ("h", 8080, "u", "pw")


def test_a_probe_that_fails_with_the_url_of_the_proxy_in_its_error_records_no_credential(monkeypatch):
    quoted = "http://u:%s@h:8080" % ENCODED
    basic = base64.b64encode(("u:%s" % PASSWORD).encode()).decode()

    def fails(call, proxies):
        raise ConnectionError("Failed to parse: %s (Proxy-Authorization: Basic %s) for %s" % (quoted, basic, PASSWORD))

    monkeypatch.setattr(_geo, "_try_each_address", fails)
    for proxy in ({"server": quoted}, {"server": "http://h:8080", "username": "u", "password": PASSWORD}):
        address, attempt = _geo._ask_one("v4", "https://echo.invalid/", False, {}, proxy, 1.0, 1.0)
        assert address is None
        _clean(attempt.line(), marks=MARKS + (basic,))


def test_the_language_fallback_on_stderr_says_no_credential(capsys):
    proxy = {"server": "http://u:%s@h:8080" % ENCODED}
    _geo._warn_locale_fallback(proxy, "OSError: Cannot reach http://u:%s@h:8080 as u:%s" % (ENCODED, PASSWORD), None)
    err = capsys.readouterr().err
    assert "could not resolve the session locale" in err
    _clean(err)


def _refusal(params: dict) -> str:
    """The words Juggler's dispatcher says about a command it refuses (``juggler/protocol/Dispatcher.js``): the params in full."""
    return ("ERROR: failed to call method 'Browser.setBrowserProxy' with parameters %s\n"
            "Found property \"<root>.road\" which is not described in this scheme" % json.dumps(params, indent=2))


class _Engine:
    """The two pipes of a connection, whose engine end the test holds."""

    def __init__(self) -> None:
        self.to_r, to_w = os.pipe()
        from_r, self.from_w = os.pipe()
        self.connection = Connection(to_w, from_r, None)

    def release(self) -> None:
        os.close(self.to_r)
        os.close(self.from_w)
        self.connection._reader.join()
        self.connection.close()


def test_a_command_the_engine_refuses_with_its_params_quoted_names_no_credential():
    params = {"type": "http", "host": "h", "port": 8080, "bypass": [], "username": "Zq9-account",
              "password": 'Zq9"Sekret\\x', "road": {}}
    engine = _Engine()
    handle = engine.connection.send_async("Browser.setBrowserProxy", params)
    os.write(engine.from_w, json.dumps({"id": handle._msg_id, "error": {"message": _refusal(params)}}).encode() + b"\0")
    with pytest.raises(ProtocolError) as caught:
        handle.wait(None)
    said = _said(caught.value)
    assert "Browser.setBrowserProxy" in said and '"host": "h"' in said
    _clean(said)
    engine.release()


def test_the_browser_output_the_core_keeps_names_no_credential():
    params = {"type": "http", "host": "h", "port": 8080, "username": "Zq9-account", "password": PASSWORD}
    basic = base64.b64encode(("Zq9-account:%s" % PASSWORD).encode()).decode()
    printed = "  ERROR: %s\nProxy-Authorization: Basic %s\nproxy http://u:%s@h:8080 failed\n" % (_refusal(params), basic, ENCODED)
    output = ProcessOutput(io.BytesIO(printed.encode()))
    output.settle()
    kept = "\n".join(output.tail(100))
    assert "which is not described" in kept
    _clean(kept, marks=MARKS + (basic,))


@pytest.mark.parametrize("cut, kept", [
    ('"password": "%s' % PLAIN, '"host": "h"'),
    ('"password": "%s\nthe next line' % PLAIN, "the next line"),
    ('"password": "%s\r\nthe next line' % PLAIN, "the next line"),
    ('"username": "%s\\' % PLAIN, '"host": "h"'),
])
def test_a_quoted_value_that_a_cut_text_leaves_open_is_taken_out(cut, kept):
    said = _proxy.without_credentials('ERROR: with parameters {"host": "h", %s' % cut)
    _clean(said)
    assert kept in said


def test_an_error_is_chained_only_to_a_cause_that_holds_no_credential():
    dirty = OSError("Failed to parse: http://u:%s@h:99999" % PLAIN)
    assert _proxy.clean_cause(dirty) is None
    outer = OSError("the request failed")
    outer.__context__ = dirty
    assert _proxy.clean_cause(outer) is None  # a traceback prints it too
    clean = OSError("connection refused")
    assert _proxy.clean_cause(clean) is clean


@pytest.mark.parametrize("said, chained", [("Failed to parse: http://u:%s@h:99999" % PLAIN, False), ("disk full", True)])
def test_the_database_error_carries_its_cause_only_when_the_cause_holds_no_credential(monkeypatch, said, chained):
    cause = OSError(said)

    def fails():
        raise cause

    monkeypatch.setattr(_geo, "ensure_geoip_mmdb", fails)
    with pytest.raises(_geo.GeoTimezoneError) as caught:
        _geo._geoip_database("203.0.113.7", True)
    _clean(_said(caught.value))
    assert (caught.value.__cause__ is cause) is chained


@pytest.mark.parametrize("password", [PLAIN, PASSWORD])
def test_a_proxy_of_the_environment_that_requests_cannot_parse_is_not_quoted(monkeypatch, password):
    for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(name, "http://u:%s@h:99999" % password)
    with pytest.raises(requests.RequestException) as caught:
        _trust.get("https://example.invalid/", timeout=5)
    _clean(_said(caught.value))
    assert "Failed to parse" in str(caught.value)


def test_a_first_command_that_is_not_a_pair_is_refused_without_printing_it():
    with pytest.raises(ValueError) as caught:
        connection._checked_first_command(("Browser.setBrowserProxy", {"password": PLAIN}, "extra"))
    _clean(_said(caught.value))


def test_the_error_of_a_proxy_that_opens_no_tunnel_says_no_credential():
    proxy = {"server": "http://u:%s@h:8080" % ENCODED}
    seen = _geo._Attempt("https://echo.invalid/", 0.1, "ProxyError", "answered 407 to CONNECT for %s, password %s" % (ENCODED, PASSWORD))
    error = _geo._proxy_rejected(parse_proxy(proxy), proxy, [seen])
    assert error.kind == "proxy_rejected" and "407" in str(error)
    _clean(str(error))


def test_an_exit_that_could_not_be_seen_is_said_without_the_credentials_its_cause_quotes():
    cause = OSError("Cannot connect to proxy http://u:%s@h:8080" % PLAIN)
    exit_ = dataclasses.replace(Exit.unmeasured(proxied=True), seen_error=cause)
    with pytest.raises(_geo.GeoTimezoneError) as caught:
        _geo.session_geo_of(exit_, "auto", {"server": "http://h:8080", "username": "u", "password": PLAIN})
    _clean(_said(caught.value))
    assert "Cannot connect to proxy" in str(caught.value) and caught.value.__cause__ is None


class _Stopped:
    """The process a launch starts: its output, and the code it has exited with (``None`` while it runs)."""

    def __init__(self, stdout, returncode):
        self.stdout, self.returncode, self.pid = stdout, returncode, 1

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15


def _launched(monkeypatch, tmp_path, returncode, printed, proxy_command, argv_extra=None):
    """``connection.launch`` against an engine that prints ``printed``, says it is ready and, while it runs, refuses its first command
    with the params quoted."""
    def spawn(executable, argv, env):
        to_r, to_w = os.pipe()
        from_r, from_w = os.pipe()
        out_r, out_w = os.pipe()
        os.write(out_w, (printed + _READY + "\n").encode())
        process = _Stopped(os.fdopen(out_r, "rb"), returncode)

        def engine():
            buffer = b""
            while returncode is None and NUL not in buffer:
                chunk = os.read(to_r, 65536)
                if not chunk:
                    break
                buffer += chunk
            if NUL in buffer:
                message = json.loads(buffer.split(NUL, 1)[0])
                reply = {"id": message["id"], "error": {"message": _refusal(message["params"])}}
                os.write(from_w, json.dumps(reply).encode() + NUL)
                while os.read(to_r, 65536):
                    pass
                process.returncode = 0
            os.close(from_w)
            os.close(out_w)
            os.close(to_r)

        if returncode is not None:
            engine()
        else:
            threading.Thread(target=engine, daemon=True).start()
        return to_w, from_r, process

    monkeypatch.setattr(connection, "_spawn_windows", spawn)
    monkeypatch.setattr(connection, "_spawn_posix", spawn)
    return connection.launch("firefox", str(tmp_path), proxy_command=proxy_command, argv_extra=argv_extra, ready_timeout=5.0)


def test_a_launch_whose_first_command_the_engine_refuses_names_no_credential(monkeypatch, tmp_path):
    params = {"type": "http", "host": "h", "port": 8080, "username": "Zq9-account", "password": PASSWORD,
              "road": Exit.unmeasured(proxied=True).to_road(ROADS["http"])}
    with pytest.raises(ProtocolError) as caught:
        _launched(monkeypatch, tmp_path, None, "", ("Browser.setBrowserProxy", params))
    assert "the engine refused the proxy" in str(caught.value)
    _clean(_said(caught.value))


def test_a_browser_that_exits_during_its_launch_is_said_without_the_credentials_of_its_command_or_output(monkeypatch, tmp_path):
    printed = "cannot open http://u:%s@h:8080\n" % PLAIN
    with pytest.raises(RuntimeError) as caught:
        _launched(monkeypatch, tmp_path, 1, printed, a_session_without_a_proxy(), argv_extra=["--url=http://u:%s@h:8080" % PLAIN])
    assert "exited during startup" in str(caught.value) and "cannot open" in str(caught.value)
    _clean(_said(caught.value))


# ── the sources ─────────────────────────────────────────────────────────────
#: What holds a credential or may hold one, by name. A message that formats one of these writes what it holds.
_HOLDS = frozenset({"server", "username", "password", "userinfo", "proxy", "proxies", "proxy_command"})
#: The calls that give back something a message may say of it.
_CLEANERS = frozenset({"shown_server", "without_credentials", "type", "len", "bool"})
_LOG_METHODS = frozenset({"debug", "info", "warning", "error", "exception", "critical", "warn"})


def _name_of(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _held(node: ast.AST):
    if isinstance(node, ast.Call) and _name_of(node.func) in _CLEANERS:
        return
    if _name_of(node) in _HOLDS:
        yield node.lineno, _name_of(node)
    for child in ast.iter_child_nodes(node):
        yield from _held(child)


def _written(sink: ast.AST):
    """What a ``raise`` or a logging call writes: every formatted value in it, and what is passed to it as it is."""
    if isinstance(sink, ast.Raise):
        call = sink.exc
        passed = call.args if isinstance(call, ast.Call) and _name_of(call.func).endswith(("Error", "Exception", "Exit")) else []
    else:
        passed = sink.args
    yield from passed
    for node in ast.walk(sink):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            yield node.right
        elif isinstance(node, ast.FormattedValue):
            yield node.value
        elif isinstance(node, ast.Call) and _name_of(node.func) == "format" and isinstance(node.func, ast.Attribute):
            yield from node.args
            yield from (keyword.value for keyword in node.keywords)


def _is_sink(node: ast.AST) -> bool:
    if isinstance(node, ast.Raise):
        return True
    if not isinstance(node, ast.Call):
        return False
    if _name_of(node.func) == "print":
        return True
    return (_name_of(node.func) in _LOG_METHODS and isinstance(node.func, ast.Attribute)
            and _name_of(node.func.value) in ("log", "logger", "logging", "warnings"))


def _leaks(source: str):
    found = set()
    for node in ast.walk(ast.parse(source)):
        if _is_sink(node):
            for written in _written(node):
                found.update(_held(written))
    return sorted(found)


def test_the_check_of_the_sources_sees_a_message_that_writes_a_proxy_as_it_is():
    assert _leaks('raise ValueError("bad %r" % server)') == [(1, "server")]
    assert _leaks('raise ValueError("bad %r" % (scheme, endpoint.password))') == [(1, "password")]
    assert _leaks('raise ValueError(f"bad {proxy!r}")') == [(1, "proxy")]
    assert _leaks('log.warning("bad %s", proxy_command)') == [(1, "proxy_command")]
    assert _leaks('print("bad {}".format(userinfo))') == [(1, "userinfo")]
    assert _leaks('raise ValueError("bad %s" % shown_server(server))') == []
    assert _leaks('raise ValueError("bad %s" % type(proxy_command).__name__)') == []
    assert _leaks('raise _proxy_rejected(attempts, proxy)') == []


def test_no_message_of_the_core_writes_a_proxy_or_its_password_as_it_is():
    package = Path(_geo.__file__).parent
    found = ["%s:%d writes %r" % (path.relative_to(package).as_posix(), line, name)
             for path in sorted(package.rglob("*.py"))
             for line, name in _leaks(path.read_text(encoding="utf-8"))]
    assert not found, "a message writes a proxy, or a password, without going through shown_server or without_credentials:\n%s" % "\n".join(found)
