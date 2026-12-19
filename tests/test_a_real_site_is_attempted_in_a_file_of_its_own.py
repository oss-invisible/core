"""Rule T41, as a check: the harmless check and the attempt on a real site live in separate files.

    "controllo innocuo e tentativo su sito reale in file separati" - in English: the outcome of a real attempt is never read as the outcome of a
    check. A test that goes to a real site depends on that site, the network and the day; a check that needs nothing outside the machine must not
    share a file, a run or a verdict with it.    (.claude/rules/test.md, T41)

This file reads every test file of the core with `ast` (never a comment, never a docstring): tests/**/test_*.py, every conftest.py under tests/ and
any test_*.py under scripts/.

WHAT IS A HOST. A string of the code counts only when the code USES it as a URL or a host, and that is decided from the syntax, in three ways:
  1. it is an argument of a sink call: goto, urlopen, urlretrieve, Request, connect, connect_ex, create_connection, open_connection, getaddrinfo,
     gethostbyname, HTTPConnection, HTTPSConnection, and get / post / put / patch / delete / head / options / request / stream when the receiver is
     requests, httpx, urllib3, aiohttp, a session, a client, `request` or `http`; the argv of subprocess.run / Popen / check_call / check_output /
     call, where an element with its `scheme://` (also `git+https://`) is a URL given to a command (`git clone <url>`);
  2. it is the value of a keyword named url, base_url, proxy, proxy_server, server, host, hostname, origin or endpoint of any call;
  3. it reaches either through a NAME: a name assigned from a string (a module constant, a local, the loop variable of `for u in SITES`, a
     `pytest.mark.parametrize` argument, a fixture that returns it) is followed to the call that uses it, through f-strings, `+`, `%` and
     `.format`; and a function of the same file that passes its parameter to a sink is a sink itself.
A string that is code run in a child interpreter (an element of an argv list that follows "-c") is parsed and scanned the same way.
A string that nothing hands to a sink (a sample for a parser, an expected value, a message, a comment, a docstring) is not a host.
The host is read from `scheme://authority` for http, https, ws, wss, ftp and socks, or from a bare `name.tld[:port][/path]` whose last label is a known
suffix.

WHAT IS REAL. A host is NOT real, and so is no reason to leave the file, when it is:
  loopback            localhost, *.localhost, 127.0.0.0/8, ::1;
  unspecified         0.0.0.0, ::;
  reserved name       the reserved top-level names .test, .example, .invalid, .localhost (RFC 2606) and .local and .internal (never resolved on the
                      public internet), and any name under them;
  TEST-NET            192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32 and 3fff::/20 (RFC 9637);
  private             an address that is not global: 10/8, 172.16/12, 192.168/16, 169.254/16, 100.64/10, 198.18/15, fc00::/7, fe80::/10. The fake web of
                      the repositories serves on loopback and on .test names; the private ranges only appear as sample addresses of a machine, and
                      nothing on the public internet answers there.
Everything else is REAL: any other name, any global address. DECISION on RFC 2606's example.com, example.net and example.org: they are reserved for
documentation but they are ordinary public hosts that answer, so a test that goes to one depends on the network exactly as one that goes to any
site, and they count as REAL. Only the reserved top-level names above do not. A real host counts even where a proxy or a guard of the test answers
it before it leaves the machine: the syntax cannot tell, so such a case is a row of the list with its why (or the host is written as a reserved name).

A REAL-SITE FILE is a test file with one real host. It is RED when
  mixed       it also holds a LOCAL-ONLY CHECK: a test function that uses at least one host and only non-real hosts (a function that uses no host
              at all is not counted: nothing in it is a check against a host), or
  unmarked    a real use is not under the repository's real-site marker: `e2e` ("needs something outside this process - the network, the real
              patched binary, or a display", the marker of pyproject.toml and of tests/test_marker_vocabulary.py; no new word was needed). A test
              function with a real use carries it on the function, on its class or as `pytestmark` of the module; real code outside a test function
              (a helper, a fixture, the module body) needs the module-level `pytestmark`; a conftest.py carries no marker, so real code there is red.

A CASE is a file + the enclosing function + the kind (`mixed`: the local-only test; `unmarked`: the function or helper with the real use), never a
line. Several occurrences in one function are one case.

THE LIST. ci/real-sites-exceptions.json holds the cases that exist today, each row with its "why". It may only SHRINK: this check reads the copy of
main (`git show origin/main:ci/real-sites-exceptions.json`) and is red on a row that main does not have, and a row whose case no longer exists is red
too ("remove the row"), so the list burns down. When main has no copy yet (the pull request that created it) the check says so and accepts.

Run by: .github/workflows/ci.yml, job `tests` (every leg, Linux and Windows, Python 3.11 to 3.14): `python -m pytest -q -rs` collects tests/.
"""
from __future__ import annotations

import ast
import ipaddress
import json
import os
import re
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_regressions.py"
LIST_PATH = "ci/real-sites-exceptions.json"
LIST_FILE = ROOT / LIST_PATH
ROW_KEYS = {"file", "function", "kind", "why"}
KINDS = ("mixed", "unmarked")
MARKER = "e2e"

RULE = ('T41 "the harmless check and the attempt on a real site live in separate files" (.claude/rules/test.md): the outcome of a real attempt is '
        'never read as the outcome of a check')
FIXES = {
    "mixed": "move the local-only check to a test file of its own (no real host in it), or move the real attempt out of this file into a file "
             "marked `pytest.mark.e2e`; a file holds one of the two",
    "unmarked": "mark the real attempt `pytest.mark.e2e` (a module-level `pytestmark = pytest.mark.e2e` in a file that holds only real attempts), "
                "or take the real host out of the test",
}

# ----------------------------------------------------------------------------------------------------------------------- what is a host
SCHEMES = {"http", "https", "ws", "wss", "ftp", "ssh", "socks4", "socks4a", "socks5", "socks5h"}
SUBPROCESS_CALLS = {"run", "Popen", "check_call", "check_output", "call"}
SINK_NAMES = {"goto", "urlopen", "urlretrieve", "Request", "connect", "connect_ex", "create_connection", "open_connection", "getaddrinfo",
              "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "HTTPConnection", "HTTPSConnection"}
VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
VERB_RECEIVERS = {"requests", "httpx", "urllib3", "aiohttp", "session", "client", "request", "http"}
SINK_KEYWORDS = {"url", "base_url", "proxy", "proxy_server", "server", "host", "hostname", "origin", "endpoint"}
NOT_A_URL_KEYWORDS = {"headers", "data", "json", "params", "body", "cookies", "auth", "timeout"}
TLDS = {"com", "net", "org", "io", "de", "fr", "it", "uk", "ru", "cn", "jp", "dev", "app", "co", "me", "us", "eu", "info", "biz", "tv", "ai", "xyz",
        "gov", "edu", "mil", "cloud", "sh", "ch", "nl", "es", "se", "no", "fi", "pl", "cz", "at", "be", "dk", "pt", "br", "in", "au", "ca", "mx",
        "kr", "tw", "hk", "sg", "tr", "ua", "gr", "il", "cc", "ly", "to", "gg", "page", "site", "online", "store", "tech", "pro", "name"}
RESERVED_TLDS = {"test", "example", "invalid", "localhost", "local", "internal"}
# IPv6 prefix reserved for documentation by RFC 9637, like 2001:db8::/32: nothing on the public internet answers there.
DOCUMENTATION_NETWORKS = (ipaddress.ip_network("3fff::/20"),)
PLACEHOLDER = "\x00"
_HOSTNAME = re.compile(r"^[A-Za-z0-9._\x00-]+$")


def parse_host(template: str) -> str | None:
    """The host of a string used as a URL or a host, or None. `template` may hold PLACEHOLDER where a value is not known."""
    text = template.strip()
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://(.*)$", text, re.S)
    if match:
        if match.group(1).lower().removeprefix("git+") not in SCHEMES:
            return None
        rest, bare = match.group(2), False
    else:
        rest, bare = (text[2:] if text.startswith("//") else text), True
    authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
    if bare and "@" in authority:                             # an e-mail address, not a host
        return None
    authority = authority.rsplit("@", 1)[-1]
    if authority.startswith("["):
        host = authority[1:].split("]", 1)[0]
    else:
        host = authority.rsplit(":", 1)[0] if re.search(r":[0-9\x00]*$", authority) else authority
    host = host.lower().rstrip(".")
    if not host:
        return None
    if PLACEHOLDER in host:
        suffix = host.rsplit(PLACEHOLDER, 1)[-1]
        if not suffix.startswith(".") or suffix.count(".") < 2:
            return None
        host = suffix.lstrip(".")
    if ":" in host:                                           # an IPv6 address
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return None
        return host
    if not _HOSTNAME.match(host):
        return None
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    if host == "localhost":
        return host
    labels = host.split(".")
    if len(labels) < 2:
        return None
    if bare and labels[-1] not in TLDS | RESERVED_TLDS:
        return None
    return host


def is_real(host: str) -> bool:
    """True when the host is a public one (see the module docstring for what is not)."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        # is_global does not agree between Python releases on the newer documentation prefix, so it is named here.
        if any(address.version == net.version and address in net for net in DOCUMENTATION_NETWORKS):
            return False
        return address.is_global
    labels = host.split(".")
    if host == "localhost" or labels[-1] in RESERVED_TLDS:
        return False
    return True


# ----------------------------------------------------------------------------------------------------------------------- the scanner
class Use:
    """One use of a host: where, which host, whether it is real, and the unit (outermost function) that holds it."""

    def __init__(self, host: str, real: bool, line: int, unit: str, is_test: bool, via: str):
        self.host, self.real, self.line, self.unit, self.is_test, self.via = host, real, line, unit, is_test, via


class Case:
    """One case: file + enclosing function + kind. `line` and `what` are only for the message and are not part of the identity."""

    def __init__(self, file: str, function: str, kind: str, line: int, what: str):
        self.file, self.function, self.kind, self.line, self.what = file, function, kind, line, what

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.file, self.function, self.kind)


def _load_script():
    """scripts/ci_regressions.py: the one reading of the e2e marker (`_e2e_aliases`, `_marks_e2e`, `_body_marks_e2e`) is that of the script; this file does
    not read the marker a second way."""
    spec = importlib.util.spec_from_file_location("ci_regressions_under_the_real_site_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


regressions = _load_script()


def _dotted(node: ast.AST) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return list(reversed(parts))
    return None


def _is_test_name(name: str) -> bool:
    return name.startswith("test")


class _Scan:
    def __init__(self, source: str):
        self.tree = ast.parse(source)
        self.docstrings = self._docstrings(self.tree)
        self.module_env: dict[str, set[str]] = {}
        self.returns: dict[str, set[str]] = {}
        self.helpers: dict[str, bool] = {}                   # function of the file that hands a parameter to a sink -> its strings need a scheme
        self.aliases: set[str] = regressions._e2e_aliases(self.tree)   # names that the module assigns to the marker
        self.module_marked = False
        self.units: list[tuple[str, ast.AST, bool, bool]] = []   # (name, node, is_test, marked)

    @staticmethod
    def _docstrings(tree: ast.AST) -> set[int]:
        found: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    found.add(id(first.value))
        return found

    # -- values: the strings an expression can hold
    def values(self, node: ast.AST | None, env: dict[str, set[str]], depth: int = 0) -> set[str]:
        """The strings an expression can hold, kept small (at most 32 of at most 20000 characters: a product of long concatenations is no host)."""
        found = self._values(node, env, depth)
        if len(found) > 32 or any(len(s) > 20000 for s in found):
            found = set(sorted((s for s in found if len(s) <= 20000), key=lambda s: (len(s), s))[:32])
        return found

    def _values(self, node: ast.AST | None, env: dict[str, set[str]], depth: int) -> set[str]:
        if node is None or depth > 8:
            return set()
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) and id(node) not in self.docstrings else set()
        if isinstance(node, ast.JoinedStr):
            out = {""}
            for part in node.values:
                if isinstance(part, ast.Constant):
                    piece = {str(part.value)}
                else:
                    piece = self.values(part.value, env, depth + 1) or {PLACEHOLDER}
                out = {a + b for a in out for b in piece}
                if len(out) > 32:
                    return set(list(out)[:32])
            return out
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.values(node.left, env, depth + 1), self.values(node.right, env, depth + 1)
            if left and not right:
                right = {PLACEHOLDER}
            if right and not left:
                left = {PLACEHOLDER}
            return {a + b for a in left for b in right}
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            return {re.sub(r"%(\([^)]*\))?[sdrif]", PLACEHOLDER, s) for s in self.values(node.left, env, depth + 1)}
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "format":
                return {re.sub(r"\{[^{}]*\}", PLACEHOLDER, s) for s in self.values(node.func.value, env, depth + 1)}
            name = node.func.id if isinstance(node.func, ast.Name) else None
            if name and name in self.returns:
                return set(self.returns[name])
            out: set[str] = set()
            for arg in list(node.args) + [k.value for k in node.keywords]:
                out |= self.values(arg, env, depth + 1)
            return out
        if isinstance(node, ast.Name):
            if node.id in env:
                return set(env[node.id])
            return set(self.module_env.get(node.id, set())) | set(self.returns.get(node.id, set()))
        if isinstance(node, (ast.Subscript, ast.Starred, ast.Await)):
            return self.values(node.value, env, depth + 1)
        if isinstance(node, ast.IfExp):
            return self.values(node.body, env, depth + 1) | self.values(node.orelse, env, depth + 1)
        if isinstance(node, ast.BoolOp):
            return set().union(*(self.values(v, env, depth + 1) for v in node.values))
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return set().union(*(self.values(e, env, depth + 1) for e in node.elts)) if node.elts else set()
        if isinstance(node, ast.Dict):
            return set().union(*(self.values(e, env, depth + 1) for e in list(node.keys) + list(node.values) if e is not None)) if node.values else set()
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            inner = dict(env)
            for gen in node.generators:
                self._bind(gen.target, self.values(gen.iter, inner, depth + 1), inner)
            return self.values(node.elt, inner, depth + 1)
        return set()

    def _bind(self, target: ast.AST, vals: set[str], env: dict[str, set[str]]) -> None:
        if isinstance(target, ast.Name):
            env.setdefault(target.id, set()).update(vals)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for e in target.elts:
                self._bind(e, vals, env)
        elif isinstance(target, ast.Starred):
            self._bind(target.value, vals, env)
        elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
            env.setdefault(target.value.id, set()).update(vals)

    def build_env(self, node: ast.AST, base: dict[str, set[str]]) -> dict[str, set[str]]:
        """The names of one unit and the strings they can hold: assignments, loops, `with ... as`, and the parametrize of its decorators."""
        env: dict[str, set[str]] = {k: set(v) for k, v in base.items()}
        for _ in range(3):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assign):
                    vals = self.values(sub.value, env)
                    for target in sub.targets:
                        self._bind(target, vals, env)
                elif isinstance(sub, ast.AnnAssign) and sub.value is not None:
                    self._bind(sub.target, self.values(sub.value, env), env)
                elif isinstance(sub, ast.AugAssign):
                    self._bind(sub.target, self.values(sub.value, env), env)
                elif isinstance(sub, (ast.For, ast.AsyncFor)):
                    self._bind(sub.target, self.values(sub.iter, env), env)
                elif isinstance(sub, ast.NamedExpr):
                    self._bind(sub.target, self.values(sub.value, env), env)
                elif isinstance(sub, (ast.With, ast.AsyncWith)):
                    for item in sub.items:
                        if item.optional_vars is not None:
                            self._bind(item.optional_vars, self.values(item.context_expr, env), env)
                elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for deco in sub.decorator_list:
                        self._parametrize(deco, env)
        return env

    def _parametrize(self, deco: ast.AST, env: dict[str, set[str]]) -> None:
        if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.func.attr == "parametrize" and len(deco.args) >= 2):
            return
        names_node = deco.args[0]
        if isinstance(names_node, ast.Constant) and isinstance(names_node.value, str):
            names = [n.strip() for n in names_node.value.split(",") if n.strip()]
        elif isinstance(names_node, (ast.List, ast.Tuple)):
            names = [e.value for e in names_node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        else:
            return
        vals = self.values(deco.args[1], env)
        for name in names:
            env.setdefault(name, set()).update(vals)

    # -- sinks
    def _sink_arguments(self, call: ast.Call) -> list[tuple[ast.AST, bool]]:
        """The expressions of a call that are used as a URL or a host, or [] when the call is no sink. The flag says the string must carry its
        `scheme://` to count (the argv of a command: `git clone <url>`, where a bare word is not a host)."""
        func = call.func
        kind = None
        if isinstance(func, ast.Attribute):
            if func.attr in SINK_NAMES:
                kind = func.attr
            elif func.attr in VERBS:
                chain = _dotted(func.value) or []
                if any(part.lower() in VERB_RECEIVERS or part.lower().endswith(("session", "client")) for part in chain):
                    kind = func.attr
        elif isinstance(func, ast.Name) and func.id in SINK_NAMES:
            kind = func.id
        elif isinstance(func, ast.Name) and func.id in self.helpers:
            return [(a, self.helpers[func.id]) for a in list(call.args) + [k.value for k in call.keywords if k.arg not in NOT_A_URL_KEYWORDS]]
        out: list[tuple[ast.AST, bool]] = []
        if kind:
            out += [(a, False) for a in list(call.args) + [k.value for k in call.keywords if k.arg not in NOT_A_URL_KEYWORDS]]
        elif (isinstance(func, ast.Attribute) and func.attr in SUBPROCESS_CALLS and "subprocess" in (_dotted(func.value) or [])) or (
                isinstance(func, ast.Name) and func.id in SUBPROCESS_CALLS):
            out += [(a, True) for a in call.args[:1]]
        out += [(k.value, False) for k in call.keywords if k.arg in SINK_KEYWORDS]
        return out

    def _calls_of(self, node: ast.AST):
        return [n for n in ast.walk(node) if isinstance(n, ast.Call)]

    def find_helpers(self) -> None:
        """A function of the file that hands one of its parameters to a sink is a sink itself (two rounds: a helper of a helper)."""
        defs = [n for n in ast.walk(self.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not _is_test_name(n.name)]
        for _ in range(2):
            for fn in defs:
                params = {a.arg for a in fn.args.args + fn.args.kwonlyargs + fn.args.posonlyargs} - {"self", "cls"}
                if not params:
                    continue
                for call in self._calls_of(fn):
                    for arg, need_scheme in self._sink_arguments(call):
                        if any(isinstance(n, ast.Name) and n.id in params for n in ast.walk(arg)):
                            self.helpers[fn.name] = self.helpers.get(fn.name, True) and need_scheme

    def uses_of(self, node: ast.AST, env: dict[str, set[str]], unit: str, is_test: bool, depth: int = 0) -> list[Use]:
        out: list[Use] = []
        for call in self._calls_of(node):
            for arg, need_scheme in self._sink_arguments(call):
                for template in self.values(arg, env):
                    if need_scheme and not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", template.strip()):
                        continue
                    host = parse_host(template)
                    if host:
                        out.append(Use(host, is_real(host), call.lineno, unit, is_test, "a sink call"))
        if depth == 0:
            out += self._script_uses(node, env, unit, is_test)
        return out

    def _script_uses(self, node: ast.AST, env: dict[str, set[str]], unit: str, is_test: bool) -> list[Use]:
        """A string handed to a child interpreter (the element after "-c" in an argv list) is code: scan it as code."""
        out: list[Use] = []
        for seq in ast.walk(node):
            if not isinstance(seq, (ast.List, ast.Tuple)):
                continue
            for i, elt in enumerate(seq.elts[:-1]):
                if isinstance(elt, ast.Constant) and elt.value == "-c":
                    for text in self.values(seq.elts[i + 1], env):
                        try:
                            inner = _Scan(text.replace(PLACEHOLDER, "0"))
                        except SyntaxError:
                            continue
                        inner.find_helpers()
                        inner_env = inner.build_env(inner.tree, {})
                        for use in inner.uses_of(inner.tree, inner_env, unit, is_test, depth=1):
                            out.append(Use(use.host, use.real, seq.lineno, unit, is_test, "a script run with -c"))
        return out

    # -- the file
    def run(self) -> tuple[list[Use], dict[str, tuple[bool, bool]], bool]:
        """(the uses, unit name -> (is a test function, carries the marker), the module carries the marker)."""
        body = self.tree.body
        self.module_marked = regressions._body_marks_e2e(body, self.aliases)
        self.find_helpers()
        # module-level env and the values that functions return (fixtures that hand out a URL)
        for stmt in body:
            if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.module_env = self.build_env(ast.Module(body=[stmt], type_ignores=[]), self.module_env)
            elif isinstance(stmt, ast.ClassDef):
                for sub in stmt.body:
                    if isinstance(sub, ast.Assign):
                        self.module_env = self.build_env(ast.Module(body=[sub], type_ignores=[]), self.module_env)
        for _ in range(2):
            for fn in [n for n in ast.walk(self.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
                local = self.build_env(fn, self.module_env)
                got: set[str] = set()
                for sub in ast.walk(fn):
                    if isinstance(sub, (ast.Return, ast.Yield)) and sub.value is not None:
                        got |= self.values(sub.value, local)
                if got:
                    self.returns.setdefault(fn.name, set()).update(got)
        uses: list[Use] = []
        units: dict[str, tuple[bool, bool]] = {}

        def marked(decos: list[ast.AST]) -> bool:
            return any(regressions._marks_e2e(d, self.aliases) for d in decos)

        def unit(name: str, node: ast.AST, is_test: bool, carries: bool) -> None:
            env = self.build_env(node, self.module_env)
            units[name] = (is_test, carries)
            uses.extend(self.uses_of(node, env, name, is_test))

        loose = [s for s in body if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        for stmt in loose:
            unit("<module>", stmt, False, False)
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                unit(stmt.name, stmt, _is_test_name(stmt.name), marked(stmt.decorator_list))
            elif isinstance(stmt, ast.ClassDef):
                class_marked = marked(stmt.decorator_list)
                for sub in stmt.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        unit(stmt.name + "." + sub.name, sub, _is_test_name(sub.name),
                             class_marked or marked(sub.decorator_list))
                    elif not isinstance(sub, (ast.Assign, ast.Expr)):
                        pass
        return uses, units, self.module_marked


def scan_source(source: str, filename: str) -> list[Case]:
    """Every case of one test file (the file is a real-site file when it has a real use; otherwise there is no case)."""
    uses, units, module_marked = _Scan(source).run()
    real = [u for u in uses if u.real]
    if not real:
        return []
    is_conftest = Path(filename).name == "conftest.py"
    cases: list[Case] = []
    by_unit: dict[str, list[Use]] = {}
    for use in uses:
        by_unit.setdefault(use.unit, []).append(use)
    for name, held in by_unit.items():
        is_test, carries = units.get(name, (False, False))
        real_here = [u for u in held if u.real]
        if real_here and not (module_marked or (carries and is_test)) :
            first = real_here[0]
            cases.append(Case(filename, name, "unmarked", first.line, "a real host `%s` (%s) with no `%s` marker on %s" % (
                first.host, first.via, MARKER, "the conftest, which carries none" if is_conftest else "the test or its module")))
        if is_test and held and not real_here:
            first = held[0]
            cases.append(Case(filename, name, "mixed", first.line, "a local-only check (host `%s`) in a file that also goes to the real host `%s` (line %d)" % (
                first.host, real[0].host, real[0].line)))
    return cases


def files_of_tests(root: Path) -> list[Path]:
    files: set[Path] = set()
    for folder, patterns in (("tests", ("test_*.py", "conftest.py")), ("scripts", ("test_*.py",))):
        if (root / folder).is_dir():
            for pattern in patterns:
                files.update(p for p in (root / folder).rglob(pattern) if "__pycache__" not in p.parts)
    return sorted(files)


def scan_tree(root: Path) -> dict[tuple[str, str, str], Case]:
    """Every case of the tree grouped by identity; the case keeps the FIRST occurrence for the message."""
    found: dict[tuple[str, str, str], Case] = {}
    for path in files_of_tests(root):
        rel = path.relative_to(root).as_posix()
        for case in scan_source(path.read_text(encoding="utf-8"), rel):
            found.setdefault(case.key, case)
    return found


# ----------------------------------------------------------------------------------------------------------------------- the list
def _message(where: str, what: str, fix: str) -> str:
    return "%s: %s. Fix: %s. Rule: %s" % (where, what, fix, RULE)


def read_rows(text: str, where: str = LIST_PATH) -> tuple[list[dict], list[str]]:
    """The rows of a list and the problems of the list itself."""
    shape = "write it as an array of {file, function, kind, why}"
    try:
        rows = json.loads(text)
    except ValueError as exc:
        return [], [_message(where, "the list is not json (%s)" % exc, shape)]
    if not isinstance(rows, list):
        return [], [_message(where, "the list is not a json array", shape)]
    problems: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    good: list[dict] = []
    for i, row in enumerate(rows):
        label = "%s row %d" % (where, i)
        if not isinstance(row, dict) or set(row) != ROW_KEYS:
            problems.append(_message(label, "a row must have exactly the keys file, function, kind, why", shape))
            continue
        if row["kind"] not in KINDS:
            problems.append(_message(label, "kind is %r, not one of %s" % (row["kind"], ", ".join(KINDS)), "use one of the kinds"))
            continue
        if not all(isinstance(row[k], str) and row[k].strip() for k in ROW_KEYS):
            problems.append(_message(label, "a field is empty or not a string (the \"why\" is mandatory)",
                                     "say in one line why this case still mixes a real site with a check"))
            continue
        key = (row["file"], row["function"], row["kind"])
        if key in seen:
            problems.append(_message(label, "the case %s::%s (%s) is listed twice" % key, "keep one row per case"))
            continue
        seen.add(key)
        good.append(row)
    return good, problems


def judge(found: dict[tuple[str, str, str], Case], rows: list[dict], main_rows: list[dict] | None) -> list[str]:
    """The problems of a tree against its list and the list of main (None: main has no copy yet)."""
    problems: list[str] = []
    listed = {(r["file"], r["function"], r["kind"]) for r in rows}
    for key, case in sorted(found.items()):
        if key not in listed:
            problems.append(_message("%s:%d (%s)" % (case.file, case.line, case.function), "real-site rule broken, kind `%s`: %s" % (case.kind, case.what),
                                     FIXES[case.kind]))
    for key in sorted(listed - set(found)):
        problems.append(_message("%s (%s)" % (LIST_PATH, "%s::%s, %s" % key),
                                 "the list has a row for a case that no longer exists", "remove the row: the list only burns down"))
    if main_rows is not None:
        on_main = {(r["file"], r["function"], r["kind"]) for r in main_rows}
        for key in sorted(listed - on_main):
            problems.append(_message("%s (%s)" % (LIST_PATH, "%s::%s, %s" % key),
                                     "the row is not in the list of origin/main: the list may only shrink",
                                     "remove the row and separate the files (real attempt in its own e2e file), do not add an exception"))
    return problems


def _main_list() -> tuple[list[dict] | None, str]:
    """(the rows of origin/main's copy or None when main has none, a note). Fails in CI when there is no origin/main to read."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    probe = subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/main"], cwd=ROOT, env=env, capture_output=True, text=True)
    if probe.returncode != 0:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("origin/main is not in this checkout: the list is read from main and from nowhere else (the job needs fetch-depth: 0)")
        pytest.skip("no origin/main in this checkout: the list of main is read in CI")
    shown = subprocess.run(["git", "show", "origin/main:" + LIST_PATH], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    if shown.returncode != 0:
        return None, "%s is not on origin/main yet: this change creates it, so there is no list of main to compare with" % LIST_PATH
    rows, problems = read_rows(shown.stdout, "origin/main:" + LIST_PATH)
    assert not problems, "\n".join(problems)
    return rows, "read from origin/main"


# ----------------------------------------------------------------------------------------------------------------------- the check on the real tree
def test_a_real_site_is_attempted_in_a_file_of_its_own_and_the_list_only_shrinks():
    rows, problems = read_rows(LIST_FILE.read_text(encoding="utf-8"))
    assert not problems, "\n".join(problems)
    main_rows, note = _main_list()
    print(note)
    problems = judge(scan_tree(ROOT), rows, main_rows)
    assert not problems, "\n%d problem(s):\n%s" % (len(problems), "\n".join(problems[:40]) + ("\n..." if len(problems) > 40 else ""))


# ----------------------------------------------------------------------------------------------------------------------- the scanner: red cases and the legitimate case beside each
def _src(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def _kinds(source: str) -> set[tuple[str, str]]:
    return {(c.function, c.kind) for c in scan_source(source, "tests/test_x.py")}


E2E = "pytestmark = pytest.mark.e2e"


@pytest.mark.parametrize("host, real", [
    ("localhost", False), ("127.0.0.1", False), ("127.8.9.10", False), ("::1", False), ("0.0.0.0", False), ("a.test", False), ("x.example", False),
    ("b.invalid", False), ("app.localhost", False), ("db.internal", False), ("192.0.2.7", False), ("198.51.100.9", False), ("203.0.113.5", False),
    ("3fff::50", False), ("10.0.0.1", False), ("192.168.1.5", False), ("172.16.0.9", False), ("100.64.0.1", False), ("169.254.10.1", False), ("fd00::1", False),
    ("github.com", True), ("api.github.com", True), ("pypi.org", True), ("example.com", True), ("www.example.org", True), ("8.8.8.8", True),
    ("2606:4700::1111", True), ("archive.mozilla.org", True),
])
def test_what_is_a_real_host_and_what_is_not(host, real):
    assert is_real(host) is real


@pytest.mark.parametrize("template, host", [
    ("https://github.com/x/y", "github.com"), ("http://127.0.0.1:8080/a?b=c", "127.0.0.1"), ("wss://u:p" "@echo.invalid:9/z", "echo.invalid"),
    ("socks5://10.0.0.1:1080", "10.0.0.1"), ("http://[::1]:80/", "::1"), ("github.com/x", "github.com"), ("localhost:9222", "localhost"),
    ("proxy.example:3128", "proxy.example"), ("https://" + PLACEHOLDER + ".example.com/p", "example.com"), ("https://" + PLACEHOLDER, None),
    ("file:///tmp/x.html", None), ("about:blank", None), ("state.json", None), ("data.db", None), ("hello", None), ("a b c", None),
])
def test_how_a_host_is_read_from_a_string(template, host):
    assert parse_host(template) == host


@pytest.mark.parametrize("source, expected", [
    # a real attempt without the marker, through each way a host reaches a sink
    (_src("def test_a(page):", "    page.goto('https://github.com/')"), {("test_a", "unmarked")}),
    (_src("import urllib.request", "def test_a():", "    urllib.request.urlopen('https://pypi.org/pypi/x/json')"), {("test_a", "unmarked")}),
    (_src("from urllib.request import urlopen", "def test_a():", "    urlopen('https://pypi.org/pypi/x/json')"), {("test_a", "unmarked")}),
    (_src("import requests", "def test_a():", "    requests.get('https://api.ipify.org')"), {("test_a", "unmarked")}),
    (_src("import socket", "def test_a():", "    socket.create_connection(('github.com', 443))"), {("test_a", "unmarked")}),
    (_src("URL = 'https://github.com/'", "def test_a(page):", "    page.goto(URL)"), {("test_a", "unmarked")}),
    (_src("def test_a(page):", "    base = 'https://api.github.com'", "    page.goto(base + '/repos')"), {("test_a", "unmarked")}),
    (_src("def test_a(page, n):", "    page.goto(f'https://api.github.com/page/{n}')"), {("test_a", "unmarked")}),
    (_src("SITES = ['https://github.com', 'https://pypi.org']", "def test_a(page):", "    for site in SITES:", "        page.goto(site)"),
     {("test_a", "unmarked")}),
    (_src("import pytest", "@pytest.mark.parametrize('url', ['https://github.com/'])", "def test_a(page, url):", "    page.goto(url)"),
     {("test_a", "unmarked")}),
    (_src("import pytest", "@pytest.fixture", "def target():", "    return 'https://github.com/'", "def test_a(page, target):", "    page.goto(target)"),
     {("test_a", "unmarked")}),
    (_src("def fetch(u):", "    return urlopen(u)", "def test_a():", "    fetch('https://pypi.org/')"), {("test_a", "unmarked")}),
    (_src("def test_a(run):", "    run(url='https://github.com/')"), {("test_a", "unmarked")}),
    (_src("def test_a(run, clean):", "    script = 'page.goto(\"https://example.com\")'", "    run([clean, '-c', script])"), {("test_a", "unmarked")}),
    # a real attempt and a local-only check in one file, with the marker on the real one
    (_src("import pytest", E2E, "def test_real(page):", "    page.goto('https://github.com/')", "def test_local(page):",
          "    page.goto('http://127.0.0.1:8000/')"), {("test_local", "mixed")}),
    (_src("import pytest", "@pytest.mark.e2e", "def test_real(page):", "    page.goto('https://github.com/')", "def test_local(page):",
          "    page.goto('http://127.0.0.1:8000/')"), {("test_local", "mixed")}),
    (_src("def test_local(page):", "    page.goto('http://a.test/')", "def test_real(page):", "    page.goto('https://github.com/')"),
     {("test_local", "mixed"), ("test_real", "unmarked")}),
    (_src("import pytest", E2E, "class TestK:", "    def test_real(self, page):", "        page.goto('https://pypi.org/')", "    def test_local(self, page):",
          "        page.goto('http://localhost:1/')"), {("TestK.test_local", "mixed")}),
])
def test_a_real_site_rule_broken_is_red(source, expected):
    assert _kinds(source) >= expected, _kinds(source)


@pytest.mark.parametrize("source", [
    # the real attempt under the marker, alone in its file
    _src("import pytest", E2E, "def test_real(page):", "    page.goto('https://github.com/')", "def test_real_too(page):", "    page.goto('https://pypi.org/')"),
    _src("import pytest", "@pytest.mark.e2e", "def test_real(page):", "    page.goto('https://github.com/')"),
    _src("import pytest", "@pytest.mark.e2e", "class TestK:", "    def test_real(self, page):", "        page.goto('https://github.com/')"),
    _src("import pytest", "e2e = pytest.mark.e2e", "@e2e", "def test_real(page):", "    page.goto('https://github.com/')"),
    # the three readings of the marker that this file did not have before it used the one of scripts/ci_regressions.py: `pytestmark = <alias>`, an annotated
    # alias and a called alias
    _src("import pytest", "e2e = pytest.mark.e2e", "pytestmark = e2e", "def test_real(page):", "    page.goto('https://github.com/')"),
    _src("import pytest", "e2e: object = pytest.mark.e2e", "@e2e", "def test_real(page):", "    page.goto('https://github.com/')"),
    _src("import pytest", "e2e = pytest.mark.e2e", "@e2e()", "def test_real(page):", "    page.goto('https://github.com/')"),
    _src("import pytest", "pytestmark = [pytest.mark.e2e, pytest.mark.wall_clock]", "def test_real(page):", "    page.goto('https://github.com/')"),
    # a file that holds only local checks, and a function with no host at all beside a real attempt under the marker
    _src("def test_a(page):", "    page.goto('http://127.0.0.1:8000/')", "def test_b(page):", "    page.goto('http://a.test/')"),
    _src("import pytest", E2E, "def test_real(page):", "    page.goto('https://github.com/')", "def test_no_host():", "    assert 1 + 1 == 2"),
    # a host that no sink uses is no host: a sample for a parser, an expected value, a message
    _src("def test_a(parse):", "    assert parse('https://github.com/x') == ('github.com', '/x')"),
    _src("def test_a(d):", "    assert d.get('github.com') is None"),
    _src("def test_a():", "    names = ['github.com', 'pypi.org']", "    assert sorted(names) == names"),
    # a comment and a docstring are never read
    _src("def test_a(page):", "    \"\"\"goes to page.goto('https://github.com/')\"\"\"", "    # page.goto('https://pypi.org/')",
         "    page.goto('http://127.0.0.1:1/')"),
    # reserved names and addresses are not real
    _src("def test_a(page):", "    page.goto('http://a.test/')", "    page.goto('http://198.51.100.9/')", "    page.goto('http://[::1]:1/')"),
    # the code of a child interpreter that goes nowhere real
    _src("def test_a(run, clean):", "    run([clean, '-c', 'page.goto(\"http://127.0.0.1:8/\")'])"),
])
def test_a_legitimate_case_is_green(source):
    assert _kinds(source) == set(), _kinds(source)


def test_a_case_is_a_file_a_function_and_a_kind_never_a_line():
    one = _src("def test_a(page):", "    page.goto('https://github.com/')", "    page.goto('https://pypi.org/')")
    shifted = "# a comment\n\n\n" + one
    assert {c.key for c in scan_source(one, "tests/test_x.py")} == {("tests/test_x.py", "test_a", "unmarked")}
    assert {c.key for c in scan_source(one, "tests/test_x.py")} == {c.key for c in scan_source(shifted, "tests/test_x.py")}


def test_a_conftest_with_a_real_host_is_red_because_it_carries_no_marker():
    source = _src("import pytest", "@pytest.fixture", "def site(page):", "    page.goto('https://github.com/')")
    assert {c.kind for c in scan_source(source, "tests/conftest.py")} == {"unmarked"}


# ----------------------------------------------------------------------------------------------------------------------- a planted violation in a tree
def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_a_planted_real_attempt_beside_a_local_check_is_red_with_where_what_fix_and_rule(tmp_path):
    root = _tree(tmp_path, {
        "tests/test_planted.py": _src("def test_local(page):", "    page.goto('http://127.0.0.1:1/')", "def test_real(page):",
                                      "    page.goto('https://github.com/')"),
        "tests/sub/conftest.py": _src("def site(page):", "    page.goto('https://pypi.org/')"),
        "scripts/test_tool.py": _src("import pytest", E2E, "def test_t(page):", "    page.goto('https://github.com/')"),   # alone and marked: green
        "tests/_helper.py": _src("def f(page):", "    page.goto('https://github.com/')"),                              # not a test file: not scanned
    })
    problems = judge(scan_tree(root), [], None)
    assert len(problems) == 3, problems
    joined = "\n".join(problems)
    for needle in ("tests/test_planted.py:2 (test_local)", "kind `mixed`", "tests/test_planted.py:4 (test_real)", "kind `unmarked`",
                   "tests/sub/conftest.py:2 (site)", "Fix:", 'Rule: T41 "the harmless check and the attempt on a real site live in separate files"'):
        assert needle in joined, needle
    assert "_helper" not in joined and "test_tool" not in joined


def test_a_tree_with_every_case_listed_is_green(tmp_path):
    root = _tree(tmp_path, {"tests/test_planted.py": _src("def test_real(page):", "    page.goto('https://github.com/')")})
    rows = [{"file": "tests/test_planted.py", "function": "test_real", "kind": "unmarked", "why": "w"}]
    assert judge(scan_tree(root), rows, rows) == []


def test_a_row_of_a_case_that_no_longer_exists_is_red(tmp_path):
    root = _tree(tmp_path, {"tests/test_planted.py": _src("def test_real(page):", "    page.goto('http://127.0.0.1:1/')")})
    rows = [{"file": "tests/test_planted.py", "function": "test_real", "kind": "unmarked", "why": "w"}]
    problems = judge(scan_tree(root), rows, rows)
    assert len(problems) == 1 and "no longer exists" in problems[0] and "remove the row" in problems[0]


def test_a_row_that_main_does_not_have_is_red_and_a_row_that_main_has_is_green(tmp_path):
    root = _tree(tmp_path, {"tests/test_planted.py": _src("def test_x(page):", "    page.goto('https://github.com/')", "def test_z(page):",
                                                          "    page.goto('https://pypi.org/')")})
    row_x = {"file": "tests/test_planted.py", "function": "test_x", "kind": "unmarked", "why": "w"}
    row_z = {"file": "tests/test_planted.py", "function": "test_z", "kind": "unmarked", "why": "w"}
    problems = judge(scan_tree(root), [row_x, row_z], [row_x])
    assert len(problems) == 1 and "test_z" in problems[0] and "may only shrink" in problems[0]
    assert judge(scan_tree(root), [row_x, row_z], [row_x, row_z]) == []
    assert judge(scan_tree(root), [row_x, row_z], None) == []  # main has no copy yet: accepted


def test_a_row_without_a_why_or_with_a_bad_kind_or_twice_is_red():
    ok = {"file": "tests/test_a.py", "function": "test_a", "kind": "mixed", "why": "w"}
    assert read_rows(json.dumps([ok]))[1] == []
    for bad in (dict(ok, why=""), dict(ok, why="   "), dict(ok, kind="both"), {k: v for k, v in ok.items() if k != "why"}):
        assert read_rows(json.dumps([bad]))[1], bad
    assert read_rows(json.dumps([ok, ok]))[1], "the same case twice"
    assert read_rows("{}")[1] and read_rows("not json")[1]


def test_the_real_list_is_well_formed():
    rows, problems = read_rows(LIST_FILE.read_text(encoding="utf-8"))
    assert not problems, "\n".join(problems)
    assert rows == sorted(rows, key=lambda r: (r["file"], r["function"], r["kind"])), "keep the list sorted (file, function, kind)"
