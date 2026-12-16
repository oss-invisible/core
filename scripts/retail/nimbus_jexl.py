"""The targeting language of Nimbus (mozjexl), evaluated the way Firefox 159 evaluates it.

Firefox evaluates a recipe's `targeting` with `FilterExpressions.eval` (toolkit/components/utils/FilterExpressions.sys.mjs:63),
which runs mozjexl (toolkit/components/utils/mozjexl.sys.mjs, one minified line: the module/line a rule is read from is
named below as `mozjexl:<module id>`, the ids being those of its bundle). This module is the same grammar and the same
value semantics (JavaScript's), nothing of its own:

  * precedence (mozjexl:99, `elements`): `&&` and `||` both 10 (so `a || b && c` is `(a || b) && c`), `==` `!=` `<` `<=`
    `>` `>=` `in` all 20, `+` `-` 30, `*` `/` `//` 40, `%` `^` 50, unary `!` highest, a transform `|t(...)`, a filter
    `[...]` and a `.member` bind to the operand before them; every binary operator is left-associative
    (mozjexl:65 `binaryOp`: it climbs while the parent's precedence is `>=`);
  * both operands of every binary operator are evaluated, `&&` and `||` included (mozjexl:95 `BinaryExpression`): an
    error in the right one is an error even when the left one decides; the value of `a && b` is `a ? b : a` and of
    `a || b` is `a ? a : b`;
  * the ternary takes everything before the `?` as its test (mozjexl:65 `ternaryStart`), returns the test itself when the
    test is truthy and there is no middle part, and is not allowed straight after a transform (mozjexl:98, the states);
  * `x in y`: a string `y` holds `x` if `y.indexOf(x) != -1`, an array `y` if one element is `== x`, anything else is false;
  * `a.b` on a value `undefined` is `undefined`, on an array reads its first element, on `null` throws (mozjexl:95
    `Identifier`); a throw anywhere makes the whole evaluation fail, and a failed evaluation does not match
    (RemoteSettingsExperimentLoader.sys.mjs:1305-1310 `evaluateJexl`, `result = null`);
  * `x[expr]` is a filter: on a boolean `expr` it keeps or drops `x`, otherwise it indexes (mozjexl:94 `_filterStatic`);
    with a relative `.name` in `expr` it filters the elements (`_filterRelative`);
  * the transforms are those of FilterExpressions.sys.mjs:30-45 and `keys`/`values`/`length`/`mapToProperty`/`versionCompare`
    below it; the ones whose result depends on a thing this module is not given (the sampling of the user, a regular
    expression) are `Unknown`, never guessed.

A value this module is not given is `Unknown(reason)`: it flows through the operators (`Unknown == 3` is unknown;
`true || Unknown` is true, `false && Unknown` is false: those decide) and a result that is still unknown at the end says why.
Being unsure is never "true".
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable, Dict, List, Optional, Tuple


class JexlError(Exception):
    """The evaluation throws in Firefox (the recipe does not match)."""


class ParseError(JexlError):
    """mozjexl refuses the text."""


class Undefined:
    """JavaScript `undefined`."""

    def __repr__(self) -> str:
        return "undefined"

    def __bool__(self) -> bool:
        return False


UNDEFINED = Undefined()


class Unknown:
    """A value that depends on something this module is not given. `truthy` is its truthiness when that is known anyway."""

    def __init__(self, reason: str, truthy: Optional[bool] = None):
        self.reason, self.truthy = reason, truthy

    def __repr__(self) -> str:
        return f"Unknown({self.reason!r})"


class JSDate:
    """A JavaScript Date: milliseconds since the epoch, NaN for an invalid one."""

    def __init__(self, ms: float):
        self.ms = ms

    def __repr__(self) -> str:
        return f"Date({self.ms})"


class UncertainList(list):
    """A list whose items are `sure` (the list itself) and `maybe`: items that are in it for some users only. Firefox
    reads such a list at one user; here only `x in list` can be answered (true, unknown or false), anything else on a
    list with `maybe` items is unknown."""

    def __init__(self, sure, maybe, what):
        super().__init__(sure)
        self.maybe, self.what = list(maybe), what


class UncertainDict(dict):
    """The same for an object: `maybe` keys are in it for some users only, and a `sure` key may have an unknown value."""

    def __init__(self, sure, maybe, what):
        super().__init__(sure)
        self.maybe, self.what = dict(maybe), what


def uncertain(v: Any) -> Optional[str]:
    """What makes `v` depend on the user, or None."""
    if isinstance(v, (UncertainList, UncertainDict)) and v.maybe:
        return f"{v.what} depends on which of {sorted(v.maybe)} the user is enrolled in" if isinstance(v, UncertainDict) \
            else f"{v.what} depends on which of {sorted(v.maybe)} the user is enrolled in"
    return None


NAN = float("nan")


# --------------------------------------------------------------------------- JavaScript semantics


def is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def truthy(v: Any) -> Optional[bool]:
    """ToBoolean; None when the value is unknown and so is its truthiness."""
    if isinstance(v, Unknown):
        return v.truthy
    if v is None or v is UNDEFINED or v is False:
        return False
    if v is True:
        return True
    if is_number(v):
        return not (v == 0 or (isinstance(v, float) and math.isnan(v)))
    if isinstance(v, str):
        return v != ""
    return True  # objects, arrays and dates


def _number_text(v: float) -> str:
    if isinstance(v, float) and math.isnan(v):
        return "NaN"
    if isinstance(v, float) and math.isinf(v):
        return "Infinity" if v > 0 else "-Infinity"
    if float(v).is_integer() and abs(v) < 1e21:
        return str(int(v))
    raise JexlError(f"the text of the number {v!r} is not read")


def to_string(v: Any) -> str:
    if v is None:
        return "null"
    if v is UNDEFINED:
        return "undefined"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if is_number(v):
        return _number_text(v)
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return ",".join("" if (x is None or x is UNDEFINED) else to_string(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    raise JexlError(f"the text of {v!r} is not read")  # a Date prints in the local time zone


def to_primitive(v: Any, hint: str) -> Any:
    if isinstance(v, JSDate):
        if hint == "number":
            return v.ms
        raise JexlError("a Date used as text is not read")
    if isinstance(v, (list, dict)):
        return to_string(v)
    return v


def to_number(v: Any) -> float:
    v = to_primitive(v, "number")
    if v is None or v is False:
        return 0
    if v is UNDEFINED:
        return NAN
    if v is True:
        return 1
    if is_number(v):
        return v
    if isinstance(v, str):
        s = v.strip()
        if s == "":
            return 0
        try:
            if re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", s):
                f = float(s)
                return int(f) if f.is_integer() and abs(f) < 2 ** 53 else f
            if re.fullmatch(r"0[xX][0-9a-fA-F]+", s):
                return int(s, 16)
            if s in ("Infinity", "+Infinity"):
                return math.inf
            if s == "-Infinity":
                return -math.inf
        except ValueError:
            pass
        return NAN
    raise JexlError(f"the number of {v!r} is not read")


def loose_equal(a: Any, b: Any) -> bool:
    """JavaScript `==`."""
    nullish = lambda x: x is None or x is UNDEFINED  # noqa: E731
    if nullish(a) or nullish(b):
        return nullish(a) and nullish(b)
    if isinstance(a, JSDate) or isinstance(b, JSDate):
        if isinstance(a, JSDate) and isinstance(b, JSDate):
            return a is b
        raise JexlError("a Date compared with something that is not a Date is not read")
    if isinstance(a, (list, dict)) and isinstance(b, (list, dict)):
        return a is b
    if isinstance(a, (list, dict)):
        a = to_string(a)
    if isinstance(b, (list, dict)):
        b = to_string(b)
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if isinstance(a, bool) and isinstance(b, bool):
        return a == b
    na, nb = to_number(a), to_number(b)
    return na == nb


def compare(op: str, a: Any, b: Any) -> bool:
    """`<` `<=` `>` `>=` after ToPrimitive(number)."""
    a, b = to_primitive(a, "number"), to_primitive(b, "number")
    if isinstance(a, str) and isinstance(b, str):
        x, y = a.encode("utf-16-le"), b.encode("utf-16-le")
        x = [x[i] | x[i + 1] << 8 for i in range(0, len(x), 2)]
        y = [y[i] | y[i + 1] << 8 for i in range(0, len(y), 2)]
    else:
        x, y = to_number(a), to_number(b)
        if (isinstance(x, float) and math.isnan(x)) or (isinstance(y, float) and math.isnan(y)):
            return False
    return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}[op]


def add(a: Any, b: Any) -> Any:
    a, b = to_primitive(a, "default"), to_primitive(b, "default")
    if isinstance(a, str) or isinstance(b, str):
        return to_string(a) + to_string(b)
    return to_number(a) + to_number(b)


def _arith(op: str, a: Any, b: Any) -> Any:
    x, y = to_number(a), to_number(b)
    if op == "-":
        return x - y
    if op == "*":
        return x * y
    if op in ("/", "//"):
        if y == 0:
            q = NAN if (x == 0 or (isinstance(x, float) and math.isnan(x))) else math.copysign(math.inf, x) * (1 if str(y)[0] != "-" else -1)
        else:
            q = x / y
        return math.floor(q) if op == "//" and not (isinstance(q, float) and (math.isnan(q) or math.isinf(q))) else q
    if op == "%":
        if y == 0 or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
            return NAN
        return math.fmod(x, y)
    if op == "^":
        try:
            return math.pow(x, y)
        except (OverflowError, ValueError):
            return NAN
    raise JexlError(op)


def js_in(a: Any, b: Any) -> Any:
    if isinstance(b, UncertainList):
        if any(loose_equal(x, a) for x in b):
            return True
        return Unknown(uncertain(b)) if any(loose_equal(x, a) for x in b.maybe) else False
    if isinstance(b, str):
        return to_string(a) in b
    if isinstance(b, list):
        return any(loose_equal(x, a) for x in b)
    return False


def member(base: Any, name: Any) -> Any:
    """`base[name]` on a value that is not undefined or null."""
    if isinstance(base, dict):
        key = name if isinstance(name, str) else to_string(name)
        if isinstance(base, UncertainDict) and key in base.maybe:
            return Unknown(uncertain(base))
        return base[key] if key in base else UNDEFINED
    if isinstance(base, list):
        if name == "length":
            return len(base)
        if is_number(name) and float(name).is_integer():
            i = int(name)
            return base[i] if 0 <= i < len(base) else UNDEFINED
        if isinstance(name, str) and re.fullmatch(r"0|[1-9]\d*", name):
            i = int(name)
            return base[i] if i < len(base) else UNDEFINED
        return UNDEFINED
    if isinstance(base, str):
        if name == "length":
            return len(base.encode("utf-16-le")) // 2
        return UNDEFINED
    if isinstance(base, (JSDate, bool)) or is_number(base):
        return UNDEFINED
    raise JexlError(f"the member {name!r} of {base!r} is not read")


# --------------------------------------------------------------------------- the lexer (mozjexl:96)

_BINARY = {"+": 30, "-": 30, "*": 40, "/": 40, "//": 40, "%": 50, "^": 50, "==": 20, "!=": 20, ">": 20, ">=": 20,
           "<": 20, "<=": 20, "&&": 10, "||": 10, "in": 20,
           "intersect": 40}  # FilterExpressions.sys.mjs:49 jexl.addBinaryOp("intersect", 40, operatorIntersect)
_PUNCT = {".": "dot", "[": "openBracket", "]": "closeBracket", "|": "pipe", "{": "openCurl", "}": "closeCurl",
          ":": "colon", ",": "comma", "(": "openParen", ")": "closeParen", "?": "question"}
_ELEMENTS = sorted(list(_BINARY) + list(_PUNCT) + ["!"], key=len, reverse=True)
_SPLIT = re.compile("(" + "|".join([
    r"'(?:(?:\\')?[^'])*'", r'"(?:(?:\\")?[^"])*"', r"\s+", r"\btrue\b", r"\bfalse\b",
    "|".join((r"\b" + re.escape(e) + r"\b") if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", e) else re.escape(e) for e in _ELEMENTS),
    r"\b[a-zA-Z_\$][a-zA-Z0-9_\$]*\b", r"(?:(?:[0-9]*\.[0-9]+)|[0-9]+)"]) + ")")
_NUMBER = re.compile(r"^-?(?:(?:[0-9]*\.[0-9]+)|[0-9]+)$")
_IDENT = re.compile(r"^[a-zA-Z_\$][a-zA-Z0-9_\$]*$")


def _tokenize(text: str) -> List[Tuple[str, Any, str]]:
    """(type, value, raw) as mozjexl:96 `getTokens` makes them: a `-` after nothing, an operator, `(`, `[`, `?` or `:`
    is the sign of the number that follows."""
    elements = [e for e in _SPLIT.split(text) if e]
    tokens: List[Tuple[str, Any, str]] = []
    negative = False
    for el in elements:
        if re.fullmatch(r"\s+", el):
            continue
        if el == "-" and (not tokens or tokens[-1][0] in ("binaryOp", "unaryOp", "openParen", "openBracket", "question", "colon")):
            negative = True
            continue
        if negative:
            el, negative = "-" + el, False
        if el[0] in "'\"":
            body = el[1:-1].replace("\\" + el[0], el[0]).replace("\\\\", "\\")
            tokens.append(("literal", body, el))
        elif _NUMBER.match(el):
            f = float(el)
            tokens.append(("literal", int(f) if f.is_integer() else f, el))
        elif el in ("true", "false"):
            tokens.append(("literal", el == "true", el))
        elif el in _BINARY:
            tokens.append(("binaryOp", el, el))
        elif el == "!":
            tokens.append(("unaryOp", el, el))
        elif el in _PUNCT:
            tokens.append((_PUNCT[el], el, el))
        elif _IDENT.match(el):
            tokens.append(("identifier", el, el))
        else:
            raise ParseError(f"Invalid expression token: {el}")
    if negative:
        raise ParseError("Invalid expression token: -")
    return tokens


# --------------------------------------------------------------------------- the parser (mozjexl:97, 98, 65)
# nodes: ("lit", v) ("ident", name, relative, from) ("unary", op, operand) ("bin", op, l, r) ("cond", test, cons, alt)
#        ("transform", name, subject, args) ("filter", subject, expr, relative) ("array", items) ("object", {k: node})


class _Parser:
    def __init__(self, tokens: List[Tuple[str, Any, str]]):
        self.t, self.i = tokens, 0
        self.relative = False

    def peek(self) -> Optional[Tuple[str, Any, str]]:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, kind: Optional[str] = None) -> Tuple[str, Any, str]:
        tok = self.peek()
        if tok is None or (kind is not None and tok[0] != kind):
            raise ParseError(f"unexpected {'end of expression' if tok is None else tok[2]}")
        self.i += 1
        return tok

    def expression(self, stops: Tuple[str, ...]) -> Any:
        """One expression ending at the end of the text or at a token of a kind in `stops` (not consumed)."""
        tree, postable = self.binary_chain(stops)
        tok = self.peek()
        if tok is not None and tok[0] == "question":
            if not postable:  # mozjexl:98: `question` is allowed after a literal-ended operand, an identifier, a member
                raise ParseError("Token ? (question) unexpected in expression")
            self.take("question")
            cons = self.expression(("colon",))
            self.take("colon")
            alt = self.expression(stops)
            return ("cond", tree, cons, alt)
        return tree

    def binary_chain(self, stops: Tuple[str, ...]) -> Tuple[Any, bool]:
        operands: List[Any] = []
        ops: List[str] = []
        operand, ends_in_transform = self.operand()
        operands.append(operand)
        while True:
            tok = self.peek()
            if tok is None or tok[0] in stops or tok[0] == "question":
                break
            if tok[0] != "binaryOp":
                raise ParseError(f"Token {tok[2]} ({tok[0]}) unexpected in expression")
            self.take()
            ops.append(tok[1])
            operand, ends_in_transform = self.operand()
            operands.append(operand)
        return self._fold(operands, ops), not ends_in_transform

    @staticmethod
    def _fold(operands: List[Any], ops: List[str]) -> Any:
        """Left-associative by precedence (mozjexl:65 `binaryOp` climbs while the parent's precedence is `>=`)."""
        out, stack = [operands[0]], []  # operator stack
        def reduce() -> None:
            op = stack.pop()
            r, l = out.pop(), out.pop()
            out.append(("bin", op, l, r))
        for op, operand in zip(ops, operands[1:]):
            while stack and _BINARY[stack[-1]] >= _BINARY[op]:
                reduce()
            stack.append(op)
            out.append(operand)
        while stack:
            reduce()
        return out[0]

    def operand(self) -> Tuple[Any, bool]:
        """(node, ended in a transform). An operand, its unary operators and what binds to it."""
        tok = self.take()
        kind = tok[0]
        if kind == "unaryOp":
            inner, ends = self.operand()
            return ("unary", tok[1], inner), ends
        node: Any
        if kind == "literal":
            node = ("lit", tok[1])
        elif kind == "identifier":
            node = ("ident", tok[1], False, None)
        elif kind == "dot":
            # a relative name: `.name` at the start of an operand (mozjexl:65 `dot`)
            name = self.take("identifier")
            self.relative = True
            node = ("ident", name[1], True, None)
        elif kind == "openParen":
            node = self.expression(("closeParen",))
            self.take("closeParen")
        elif kind == "openBracket":
            items: List[Any] = []
            if self.peek() is not None and self.peek()[0] == "closeBracket":
                self.take()
            else:
                while True:
                    items.append(self.expression(("comma", "closeBracket")))
                    if self.take()[0] == "closeBracket":
                        break
            node = ("array", items)
        elif kind == "openCurl":
            fields: Dict[str, Any] = {}
            if self.peek() is not None and self.peek()[0] == "closeCurl":
                self.take()
            else:
                while True:
                    key = self.take("identifier")[1]
                    self.take("colon")
                    fields[key] = self.expression(("comma", "closeCurl"))
                    if self.take()[0] == "closeCurl":
                        break
            node = ("object", fields)
        else:
            raise ParseError(f"Token {tok[2]} ({tok[0]}) unexpected in expression")
        ends_in_transform = False
        while True:
            nxt = self.peek()
            if nxt is None:
                break
            if nxt[0] == "dot":
                self.take()
                node = ("ident", self.take("identifier")[1], False, node)
                ends_in_transform = False
            elif nxt[0] == "openBracket":
                self.take()
                saved, self.relative = self.relative, False
                expr = self.expression(("closeBracket",))
                self.take("closeBracket")
                node = ("filter", node, expr, self.relative)
                self.relative = saved
                ends_in_transform = False
            elif nxt[0] == "pipe":
                self.take()
                name = self.take("identifier")[1]
                args: List[Any] = []
                if self.peek() is not None and self.peek()[0] == "openParen":
                    self.take()
                    if self.peek() is not None and self.peek()[0] == "closeParen":
                        self.take()
                    else:
                        while True:
                            args.append(self.expression(("comma", "closeParen")))
                            if self.take()[0] == "closeParen":
                                break
                node = ("transform", name, node, args)
                ends_in_transform = True
            else:
                break
        return node, ends_in_transform


def parse(text: str) -> Any:
    """The tree of a targeting text (newlines, tabs and carriage returns are spaces: FilterExpressions.sys.mjs:61)."""
    parser = _Parser(_tokenize(re.sub(r"[\t\n\r]", " ", text)))
    if parser.peek() is None:
        return None
    tree = parser.expression(())
    if parser.peek() is not None:
        raise ParseError(f"Token {parser.peek()[2]} unexpected in expression")
    return tree


# --------------------------------------------------------------------------- evaluation


class Evaluator:
    """`lookup(name)` gives the value of a context name (Unknown for one it is not given); `transforms` maps a transform
    name to a function of (subject, *args)."""

    def __init__(self, lookup: Callable[[str], Any], transforms: Dict[str, Callable[..., Any]]):
        self.lookup, self.transforms = lookup, transforms

    def evaluate(self, tree: Any, rel: Any = None) -> Any:
        kind = tree[0]
        return getattr(self, "_" + kind)(tree, rel)

    def _lit(self, n, rel):
        return n[1]

    def _array(self, n, rel):
        return [self.evaluate(x, rel) for x in n[1]]

    def _object(self, n, rel):
        return {k: self.evaluate(v, rel) for k, v in n[1].items()}

    def _ident(self, n, rel):
        _, name, relative, base = n
        if base is not None:
            b = self.evaluate(base, rel)
            if isinstance(b, Unknown):
                return Unknown(f"{b.reason}.{name}")
            if b is UNDEFINED:
                return UNDEFINED
            if isinstance(b, list):
                b = b[0] if b else UNDEFINED
                if b is UNDEFINED:
                    raise JexlError(f"an empty array has no member {name}")
            if b is None:
                raise JexlError(f"null has no member {name}")
            if uncertain(b) and not isinstance(b, UncertainDict):
                return Unknown(uncertain(b))
            return member(b, name)
        if relative:
            if rel is None or rel is UNDEFINED:
                return UNDEFINED
            if isinstance(rel, Unknown):
                return Unknown(f"{rel.reason}.{name}")
            if rel is None:
                raise JexlError(f"null has no member {name}")
            return member(rel, name)
        return self.lookup(name)

    def _unary(self, n, rel):
        v = self.evaluate(n[2], rel)
        t = truthy(v)
        if t is None:
            return Unknown(v.reason, truthy=None)
        return not t

    def _bin(self, n, rel):
        _, op, ln, rn = n
        a, b = self.evaluate(ln, rel), self.evaluate(rn, rel)  # both are always evaluated
        if op in ("&&", "||"):
            ta, tb = truthy(a), truthy(b)
            if op == "&&":
                if ta is False:
                    return a
                if ta is True:
                    return b
                # a is unknown: the value is a (falsy) or b
                reason = a.reason if isinstance(a, Unknown) else "unknown operand"
                return Unknown(reason, truthy=False if tb is False else None)
            if ta is True:
                return a
            if ta is False:
                return b
            reason = a.reason if isinstance(a, Unknown) else "unknown operand"
            return Unknown(reason, truthy=True if tb is True else None)
        for v in (a, b):
            if isinstance(v, Unknown):
                return Unknown(v.reason)
        for v, other_side_in in ((a, False), (b, op == "in")):
            if uncertain(v) and not other_side_in:
                return Unknown(uncertain(v))
        if op == "==":
            return loose_equal(a, b)
        if op == "!=":
            return not loose_equal(a, b)
        if op in ("<", "<=", ">", ">="):
            return compare(op, a, b)
        if op == "in":
            return js_in(a, b)
        if op == "intersect":
            return Unknown("the operator intersect is not evaluated (no pinned recipe uses it)")
        if op == "+":
            return add(a, b)
        return _arith(op, a, b)

    def _cond(self, n, rel):
        test = self.evaluate(n[1], rel)
        t = truthy(test)
        if t is None:
            # the other branches are still evaluated by Firefox only when taken: a throw in the one not taken is not one
            return Unknown(test.reason)
        if t:
            return self.evaluate(n[2], rel) if n[2] is not None else test
        return self.evaluate(n[3], rel)

    def _transform(self, n, rel):
        _, name, subject_node, arg_nodes = n
        fn = self.transforms.get(name)
        if fn is None:
            raise JexlError(f"Transform '{name}' is not defined.")
        subject = self.evaluate(subject_node, rel)
        args = [self.evaluate(a, rel) for a in arg_nodes]
        for v in [subject] + args:
            if isinstance(v, Unknown):
                return Unknown(v.reason)
            if uncertain(v):
                return Unknown(uncertain(v))
        return fn(subject, *args)

    def _filter(self, n, rel):
        _, subject_node, expr, relative = n
        subject = self.evaluate(subject_node, rel)
        if isinstance(subject, Unknown):
            self.evaluate(expr, rel)  # a throw in it is a throw
            return Unknown(subject.reason)
        if relative:
            if subject is UNDEFINED:
                return UNDEFINED
            items = subject if isinstance(subject, list) else [subject]
            keep = []
            for item in items:
                t = truthy(self.evaluate(expr, item))
                if t is None:
                    return Unknown("a filter whose test is unknown")
                if t:
                    keep.append(item)
            return keep
        key = self.evaluate(expr, rel)
        if isinstance(key, Unknown):
            return Unknown(key.reason)
        if isinstance(key, bool):
            return subject if key else UNDEFINED
        if subject is UNDEFINED:
            return UNDEFINED
        if subject is None:
            raise JexlError("null has no members")
        if uncertain(subject) and not isinstance(subject, UncertainDict):
            return Unknown(uncertain(subject))
        return member(subject, key)


# --------------------------------------------------------------------------- the text of a tree


def unparse(node: Any) -> str:
    """A text of a tree that parses to the same tree (parentheses where an operand is a binary or a conditional)."""
    kind = node[0]
    if kind == "lit":
        v = node[1]
        return ("'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'") if isinstance(v, str) else \
            ("true" if v is True else "false" if v is False else str(v))
    if kind == "ident":
        _, name, relative, base = node
        return (unparse(base) + "." + name) if base is not None else ("." + name if relative else name)
    wrap = lambda n: f"({unparse(n)})" if n[0] in ("bin", "cond") else unparse(n)  # noqa: E731
    if kind == "unary":
        return node[1] + wrap(node[2])
    if kind == "bin":
        return f"{wrap(node[2])} {node[1]} {wrap(node[3])}"
    if kind == "cond":
        return f"{unparse(node[1])} ? {unparse(node[2])} : {unparse(node[3])}"
    if kind == "transform":
        args = f"({', '.join(unparse(a) for a in node[3])})" if node[3] else ""
        return f"{wrap(node[2])}|{node[1]}{args}"
    if kind == "filter":
        return f"{wrap(node[1])}[{unparse(node[2])}]"
    if kind == "array":
        return "[" + ", ".join(unparse(i) for i in node[1]) + "]"
    if kind == "object":
        return "{" + ", ".join(f"{k}: {unparse(v)}" for k, v in node[1].items()) + "}"
    raise JexlError(kind)
