"""A conservative evaluator for the targeting expressions of Nimbus recipes (JEXL).

One question only: is this expression TRUE for EVERY Windows user of the release channel of one
Firefox version, whoever that user is? The answer is one of three:

    True      the expression is true for every such user
    False     the expression is false for every such user
    Unknown   it depends on the user (a locale, a region, a preference, the profile, the other
              rollouts, ...), or it is a form this module does not decide

Only four facts are known: the update channel is "release", the version is the one given (a release
user may run a point release of it, so the version is a RANGE: the version itself up to its highest
point release), the operating system is Windows. Everything else is unknown, and a form that is not
read exactly (an operator, a transform, a syntax) is unknown too. Being unsure is never "true".

An unknown or false result says WHICH part of the expression decided it (the text of that part), so
that a recipe left out can say why.
"""
from __future__ import annotations

import re
from typing import Any, List, Optional, Tuple

#: What a user of the release channel on Windows is, besides the version.
KNOWN_FACTS = {
    "browserSettings.update.channel": "release",
    "os.isWindows": True,
    "os.isMac": False,
    "os.isLinux": False,
}

#: The version range of "a release user of version V" is V up to V.<this>: a point release may exist.
_HIGHEST_POINT_RELEASE = "99999"


class ParseError(Exception):
    """The text is not a form this module reads."""


# --------------------------------------------------------------------------- versions


def _parse_part(part: str) -> Tuple[int, str, int, str]:
    """One dotted part of a Mozilla version as (numA, strB, numC, extraD), as nsVersionComparator reads it."""
    if part == "*":
        return (2 ** 31 - 1, "", 0, "")
    m = re.match(r"([+-]?\d+)?(.*)$", part, re.S)
    num_a = int(m.group(1)) if m.group(1) else 0
    rest = m.group(2)
    if rest.startswith("+"):  # "1+" is "2pre"
        return (num_a + 1, "pre", 0, "")
    if not rest:
        return (num_a, "", 0, "")
    cut = next((i for i, c in enumerate(rest) if c.isdigit() or (c in "+-" and rest[i + 1:i + 2].isdigit())), None)
    if cut is None:
        return (num_a, rest, 0, "")
    m = re.match(r"[+-]?\d+", rest[cut:])
    return (num_a, rest[:cut], int(m.group()), rest[cut + m.end():])


def _cmp_text(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:  # a part with no text is later than one with text: 1.0 > 1.0pre
        return 1
    if not b:
        return -1
    return -1 if a < b else 1


def version_compare(a: str, b: str) -> int:
    """Services.vc.compare: -1, 0 or 1."""
    pa, pb = a.split("."), b.split(".")
    for i in range(max(len(pa), len(pb))):
        x = _parse_part(pa[i]) if i < len(pa) else (0, "", 0, "")
        y = _parse_part(pb[i]) if i < len(pb) else (0, "", 0, "")
        for r in ((x[0] > y[0]) - (x[0] < y[0]), _cmp_text(x[1], y[1]), (x[2] > y[2]) - (x[2] < y[2]), _cmp_text(x[3], y[3])):
            if r:
                return r
    return 0


# --------------------------------------------------------------------------- tokens


_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<str>'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")
  | (?P<id>[A-Za-z_$][A-Za-z0-9_$]*)
  | (?P<op>&&|\|\||==|!=|<=|>=|[<>!+\-*/%()\[\],.|?:{}])
""", re.X | re.S)


def _tokens(text: str) -> List[Tuple[str, str, int, int]]:
    out, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise ParseError(text[pos:pos + 40])
        if m.lastgroup != "ws":
            out.append((m.lastgroup, m.group(), m.start(), m.end()))
        pos = m.end()
    return out


# --------------------------------------------------------------------------- the tree

# a node is a tuple whose last two items are the span of its text: ("kind", ..., start, end)
_BINARY = {"==": 20, "!=": 20, "<": 20, "<=": 20, ">": 20, ">=": 20, "in": 20,
           "+": 30, "-": 30, "*": 40, "/": 40, "%": 40}


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.toks = _tokens(text)
        self.i = 0

    def peek(self) -> Optional[Tuple[str, str, int, int]]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def take(self, value: Optional[str] = None):
        t = self.peek()
        if t is None or (value is not None and t[1] != value):
            raise ParseError(self.text[t[2]:t[2] + 40] if t else "(end of text)")
        self.i += 1
        return t

    def at(self, value: str) -> bool:
        t = self.peek()
        return t is not None and t[0] in ("op", "id") and t[1] == value

    def parse(self):
        node = self.logical()
        if self.peek() is not None:
            raise ParseError(self.text[self.peek()[2]:self.peek()[2] + 40])
        return node

    # && and || are read only when they are not mixed at one level: the grammar's precedence between
    # them is not relied on, so a mixture without parentheses is a form this module does not read.
    def logical(self):
        first = self.binary(20)
        operands, ops = [first], []
        while self.at("&&") or self.at("||"):
            ops.append(self.take()[1])
            operands.append(self.binary(20))
        if len(set(ops)) > 1:
            raise ParseError(self.text[first[-2]:operands[-1][-1]])
        node = first
        for op, right in zip(ops, operands[1:]):
            node = ("logic", op, node, right, first[-2], right[-1])
        return node

    def binary(self, min_prec: int):
        left = self.unary()
        while True:
            t = self.peek()
            op = t[1] if t and t[0] in ("op", "id") and t[1] in _BINARY else None
            if op is None or _BINARY[op] < min_prec:
                return left
            self.take()
            right = self.binary(_BINARY[op] + 1)
            left = ("bin", op, left, right, left[-2], right[-1])

    def unary(self):
        t = self.peek()
        if t and t[1] in ("!", "-") and t[0] == "op":
            self.take()
            operand = self.unary()
            return ("not" if t[1] == "!" else "neg", operand, t[2], operand[-1])
        return self.postfix(self.primary())

    def postfix(self, node):
        while True:
            t = self.peek()
            if t is None:
                return node
            if t[1] == "." and t[0] == "op":
                self.take()
                name = self.take()
                if name[0] != "id":
                    raise ParseError(self.text[name[2]:name[2] + 40])
                node = ("member", node, name[1], node[-2], name[3])
            elif t[1] == "[" and t[0] == "op":
                self.take()
                index = self.logical()
                end = self.take("]")
                node = ("index", node, index, node[-2], end[3])
            elif t[1] == "|" and t[0] == "op":
                self.take()
                name = self.take()
                if name[0] != "id":
                    raise ParseError(self.text[name[2]:name[2] + 40])
                args, end = [], name[3]
                if self.at("("):
                    self.take("(")
                    if not self.at(")"):
                        args.append(self.logical())
                        while self.at(","):
                            self.take(",")
                            args.append(self.logical())
                    end = self.take(")")[3]
                node = ("transform", node, name[1], args, node[-2], end)
            else:
                return node

    def primary(self):
        t = self.take()
        kind, value, start, end = t
        if kind == "num":
            return ("lit", float(value) if "." in value else int(value), start, end)
        if kind == "str":
            body = value[1:-1]
            return ("lit", re.sub(r"\\(.)", r"\1", body), start, end)
        if kind == "id":
            if value in ("true", "false"):
                return ("lit", value == "true", start, end)
            if value == "null":
                return ("lit", None, start, end)
            return ("id", value, start, end)
        if value == "(":
            node = self.logical()
            close = self.take(")")
            return (node[0],) + node[1:-2] + (start, close[3])  # the span includes the parentheses
        if value == "[":
            items = []
            if not self.at("]"):
                items.append(self.logical())
                while self.at(","):
                    self.take(",")
                    items.append(self.logical())
            close = self.take("]")
            return ("list", items, start, close[3])
        raise ParseError(self.text[start:start + 40])


# --------------------------------------------------------------------------- values


class Unknown:
    """A value that depends on the user, or a form that is not read; `part` is the text that made it so."""

    def __init__(self, part: str):
        self.part = part


class Known:
    """A decided value; `part` is, for a false boolean, the text of the part that made it false."""

    def __init__(self, value: Any, part: str = ""):
        self.value, self.part = value, part


class Many:
    """The same value for each version of the range (a release user may run a point release)."""

    def __init__(self, values: List[Any], part: str):
        self.values, self.part = values, part


def _collapse(r):
    """A Many that agrees is one value; one that does not is unknown."""
    if isinstance(r, Many):
        first = r.values[0]
        if all(type(v) is type(first) and v == first for v in r.values):
            return Known(first, r.part)
        return Unknown(r.part)
    return r


def _wraps(text: str) -> bool:
    """True when the first parenthesis of `text` closes at its last character (outside any string)."""
    depth, quote = 0, None
    for i, c in enumerate(text):
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i == len(text) - 1
    return False


class _Evaluator:
    def __init__(self, text: str, version: str):
        self.text = text
        self.versions = [version, f"{version}.{_HIGHEST_POINT_RELEASE}"]

    def part(self, node) -> str:
        """The text of a node, without the parentheses that wrap all of it."""
        text = self.text[node[-2]:node[-1]].strip()
        while text.startswith("(") and text.endswith(")") and _wraps(text):
            text = text[1:-1].strip()
        return text

    def raw(self, node):
        """The value of a node; a version-dependent one stays one value per version."""
        return getattr(self, "_" + node[0])(node)

    def ev(self, node):
        return _collapse(self.raw(node))

    def _lit(self, node):
        return Known(node[1])

    def _list(self, node):
        items = [self.ev(n) for n in node[1]]
        bad = next((i for i in items if isinstance(i, Unknown)), None)
        return bad if bad else Known([i.value for i in items])

    def _name(self, node) -> Optional[str]:
        """The dotted name of an identifier chain, or None."""
        if node[0] == "id":
            return node[1]
        if node[0] == "member":
            base = self._name(node[1])
            return f"{base}.{node[2]}" if base else None
        return None

    def _id(self, node):
        return self._lookup(node)

    def _member(self, node):
        return self._lookup(node)

    def _index(self, node):
        return Unknown(self.part(node))

    def _lookup(self, node):
        name = self._name(node)
        if name == "version":
            return Many(list(self.versions), self.part(node))
        if name in KNOWN_FACTS:
            return Known(KNOWN_FACTS[name])
        return Unknown(self.part(node))

    def _transform(self, node):
        _, base, name, args, _s, _e = node
        subject = self.raw(base)
        if name != "versionCompare" or len(args) != 1:
            return Unknown(self.part(node))
        arg = self.ev(args[0])
        if isinstance(subject, Unknown):
            return Unknown(subject.part)
        if not (isinstance(subject, Many) and isinstance(arg, Known) and isinstance(arg.value, str)):
            return Unknown(self.part(node))
        lo, hi = self.versions[0], self.versions[-1]
        # a version strictly inside the range (a point release of this one) splits the users:
        # versionCompare would be zero for some of them, which two probes would not show
        if version_compare(lo, arg.value) < 0 and version_compare(arg.value, hi) < 0:
            return Unknown(self.part(node))
        return Many([version_compare(v, arg.value) for v in subject.values], self.part(node))

    def _not(self, node):
        inner = self.ev(node[1])
        if isinstance(inner, Unknown):
            return inner
        if not isinstance(inner, Known) or not isinstance(inner.value, bool):
            return Unknown(self.part(node))
        return Known(not inner.value, self.part(node) if inner.value else "")

    def _neg(self, node):
        inner = self.ev(node[1])
        if isinstance(inner, Known) and isinstance(inner.value, (int, float)) and not isinstance(inner.value, bool):
            return Known(-inner.value)
        return Unknown(inner.part if isinstance(inner, Unknown) else self.part(node))

    def _logic(self, node):
        _, op, a_node, b_node, _s, _e = node
        a, b = self.ev(a_node), self.ev(b_node)
        results = []
        for r, n in ((a, a_node), (b, b_node)):
            if isinstance(r, Known) and not isinstance(r.value, bool):
                r = Unknown(self.part(n))  # a value that is not a boolean is not read as one
            results.append(r)
        a, b = results
        want = op == "||"  # the value that decides: true for ||, false for &&
        decisive = [r for r in (a, b) if isinstance(r, Known) and r.value is want]
        if decisive:
            return Known(want, "" if want else decisive[0].part)
        unknown = next((r for r in (a, b) if isinstance(r, Unknown)), None)
        if unknown:
            return unknown
        # neither operand decided it and none is unknown: && of trues is true, || of falses is false
        return Known(not want, self.part(node) if want else "")

    def _bin(self, node):
        _, op, ln, rn, _s, _e = node
        a, b = self.raw(ln), self.raw(rn)
        for r, n in ((a, ln), (b, rn)):
            if isinstance(r, Unknown):
                # the comparison is the part when one side is a plain name or call; otherwise the side already says which
                return Unknown(self.part(node)) if n[0] in ("id", "member", "index", "transform", "lit", "list") else r
        text = self.part(node)
        if op == "in":
            if not (isinstance(b, Known) and isinstance(b.value, list) and isinstance(a, Known)):
                return Unknown(text)
            hit = a.value in b.value
            return Known(hit, "" if hit else text)
        if not (isinstance(a, Known) and isinstance(b, Known)) and not (
                isinstance(a, Many) and isinstance(b, Known) and op in ("<", "<=", ">", ">=", "==", "!=")):
            return Unknown(text)
        left = a.values if isinstance(a, Many) else [a.value]
        right = b.value
        out = []
        for x in left:
            r = _compare(op, x, right)
            if r is None:
                return Unknown(text)
            out.append(r)
        if isinstance(a, Many):
            return Many(out, text)
        return Known(out[0], "" if out[0] else text)


def _compare(op: str, x: Any, y: Any) -> Optional[Any]:
    """The comparison of two decided values, or None when this module does not read that pair."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    if op in ("==", "!="):
        if type(x) is not type(y) and not (number(x) and number(y)):
            return None
        return (x == y) if op == "==" else (x != y)
    if op in ("<", "<=", ">", ">="):
        if not (number(x) and number(y)):
            return None
        return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]
    if number(x) and number(y):
        return {"+": x + y, "-": x - y, "*": x * y, "/": (x / y if y else None)}.get(op)
    return None


# --------------------------------------------------------------------------- the one entry point


def decide(targeting: Optional[str], version: str) -> Tuple[Optional[bool], str]:
    """(True | False | None, the deciding part) for every Windows release user of `version`.

    None means unknown; the text is the part that is not decided (or, for False, the part that is false).
    """
    if targeting is None or not targeting.strip():
        return None, "(no targeting text)"
    try:
        tree = _Parser(targeting).parse()
    except ParseError as exc:
        return None, str(exc)
    result = _Evaluator(targeting, version).ev(tree)
    if isinstance(result, Unknown):
        return None, result.part
    if not isinstance(result.value, bool):
        return None, targeting.strip()
    return result.value, result.part
