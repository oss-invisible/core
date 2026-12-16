"""The default value a pref has in a RELEASE build of Firefox on Windows, read from the source files that give it.

Three files give a pref its default: modules/libpref/init/StaticPrefList.yaml (`- name:` / `type:` / `value:`),
modules/libpref/init/all.js and browser/app/profile/firefox.js (`pref("name", value);`). Each is preprocessed:
`#ifdef`, `#ifndef`, `#if`, `#elif`, `#else`, `#endif` select lines, and a StaticPrefList value may be a macro such as
`@IS_NIGHTLY_BUILD@`. This module reads those, and only those, with the build conditions of the release channel on
Windows (FACTS below). The rule that keeps it honest: anything it cannot decide is an error, never a guess:

  * a condition that names something FACTS does not say                 -> Undecidable
  * a value that is not a literal or a macro of the form IS_X / IS_NOT_X -> Undecidable
  * a pref with no active definition, or with two                       -> Undecidable

Only the conditions that enclose the pref's own lines are evaluated; the rest of a file is never looked at.
"""
from __future__ import annotations

import functools
import re
from typing import Any, Dict, List, Optional, Tuple


class Undecidable(Exception):
    """The source does not let this module decide, and a guess is not made."""


#: What the build is: a release-channel Firefox on Windows. Each name is a preprocessor define; `True` = defined.
#: A name that is not here is not known, and a condition that needs it is not decided.
FACTS: Dict[str, bool] = {
    # Windows
    "XP_WIN": True,
    "XP_MACOSX": False, "XP_DARWIN": False, "XP_IOS": False, "XP_LINUX": False, "XP_UNIX": False,
    "XP_SOLARIS": False, "XP_OPENBSD": False, "XP_FREEBSD": False,
    "ANDROID": False, "MOZ_WIDGET_ANDROID": False, "MOZ_WIDGET_GTK": False,
    # the release channel: RELEASE_OR_BETA is defined for release and beta, the other two never on release
    "RELEASE_OR_BETA": True,
    "NIGHTLY_BUILD": False, "EARLY_BETA_OR_EARLIER": False,
    # a build that is not a debug build
    "DEBUG": False,
    # an official browser build: browser/moz.configure:6 implies MOZ_SERVICES_HEALTHREPORT, and
    # toolkit/moz.configure:3544-3557 defines MOZ_DATA_REPORTING when any service that uploads data is on
    "MOZ_SERVICES_HEALTHREPORT": True, "MOZ_DATA_REPORTING": True,
}

_DIRECTIVE = re.compile(r"^#(ifdef|ifndef|if|elif|else|endif)\b\s*(.*?)\s*$")
_MACRO = re.compile(r"^@IS_(NOT_)?([A-Z0-9_]+)@$")


# --------------------------------------------------------------------------- conditions


def _tokens(expr: str) -> List[str]:
    out = re.findall(r"defined\s*\(\s*[A-Za-z0-9_]+\s*\)|&&|\|\||!|\(|\)|[A-Za-z_][A-Za-z0-9_]*|\d+|\S", expr)
    return [re.sub(r"\s+", "", t) for t in out]


def _eval_condition(expr: str) -> bool:
    toks = _tokens(expr)
    pos = 0

    def peek() -> Optional[str]:
        return toks[pos] if pos < len(toks) else None

    def take() -> str:
        nonlocal pos
        pos += 1
        return toks[pos - 1]

    def name_value(name: str) -> bool:
        if name not in FACTS:
            raise Undecidable(f"the condition {expr!r} needs {name}, which the release build on Windows is not known to have or lack")
        return FACTS[name]

    def atom() -> bool:
        t = peek()
        if t is None:
            raise Undecidable(f"the condition {expr!r} ends early")
        take()
        if t == "!":
            return not atom()
        if t == "(":
            v = disj()
            if peek() != ")":
                raise Undecidable(f"the condition {expr!r} has an unclosed parenthesis")
            take()
            return v
        m = re.fullmatch(r"defined\(([A-Za-z0-9_]+)\)", t)
        if m:
            return name_value(m.group(1))
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", t):
            return name_value(t)
        raise Undecidable(f"the condition {expr!r} has a form that is not read: {t!r}")

    def conj() -> bool:
        v = atom()
        while peek() == "&&":
            take()
            v = atom() and v  # both sides are read: a name that is not known is never skipped
        return v

    def disj() -> bool:
        v = conj()
        while peek() == "||":
            take()
            v = conj() or v
        return v

    value = disj()
    if peek() is not None:
        raise Undecidable(f"the condition {expr!r} has a form that is not read: {peek()!r}")
    return value


def _condition_text(kind: str, arg: str) -> str:
    if kind == "ifdef":
        return f"defined({arg})"
    if kind == "ifndef":
        return f"!defined({arg})"
    return arg


Frames = Tuple[Tuple[Optional[str], ...], ...]


def _frames_per_line(lines: List[str]) -> List[Frames]:
    """For each line, the conditional blocks it is in: one tuple of conditions per block, the last one the branch it is in
    (None is `#else`). Nothing is evaluated here."""
    stack: List[List[Optional[str]]] = []
    out: List[Frames] = []
    for number, line in enumerate(lines, 1):
        m = _DIRECTIVE.match(line)
        if m:
            kind, arg = m.groups()
            if kind in ("ifdef", "ifndef", "if"):
                stack.append([_condition_text(kind, arg)])
            elif kind == "elif":
                stack[-1].append(arg)
            elif kind == "else":
                stack[-1].append(None)
            else:
                if not stack:
                    raise Undecidable(f"line {number}: #endif without a block")
                stack.pop()
            out.append(tuple(tuple(f) for f in stack))  # a directive belongs to the blocks outside it, near enough: it is never a value line
            continue
        out.append(tuple(tuple(f) for f in stack))
    if stack:
        raise Undecidable("a conditional block is not closed")
    return out


def _active(frames: Frames) -> bool:
    for branches in frames:
        *before, last = branches
        if any(c is not None and _eval_condition(c) for c in before):
            return False
        if last is not None and not _eval_condition(last):
            return False
    return True


# --------------------------------------------------------------------------- values


def _literal(text: str, where: str) -> Any:
    t = text.strip()
    if t in ("true", "false"):
        return t == "true"
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    m = _MACRO.match(t)
    if m:
        negate, name = m.groups()
        if name not in FACTS:
            raise Undecidable(f"{where}: the macro {t} needs {name}, which the release build on Windows is not known to have or lack")
        return FACTS[name] != bool(negate)
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" and "\\" not in t and t[0] not in t[1:-1]:
        return t[1:-1]
    raise Undecidable(f"{where}: a value that is not a literal or a macro: {t!r}")


def _kind_of(static_type: str, where: str) -> type:
    low = static_type.lower()
    if "bool" in low:
        return bool
    if "string" in low:
        return str
    if "int" in low:
        return int
    raise Undecidable(f"{where}: a pref of type {static_type!r}, which is not a boolean, an integer or a string")


@functools.lru_cache(maxsize=8)
def _lines_with_frames(text: str) -> Tuple[List[str], List[Frames]]:
    lines = text.split("\n")
    return lines, _frames_per_line(lines)


def _from_static_list(text: str, name: str) -> List[Any]:
    lines, frames = _lines_with_frames(text)
    found: List[Any] = []
    starts = [i for i, l in enumerate(lines) if l.rstrip() == f"- name: {name}"]
    for start in starts:
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- name:")), len(lines))
        if not _active(frames[start]):
            continue
        types = [lines[i].split(":", 1)[1].strip() for i in range(start + 1, end)
                 if lines[i].startswith("  type:") and _active(frames[i])]
        values = [lines[i].split(":", 1)[1] for i in range(start + 1, end)
                  if lines[i].startswith("  value:") and _active(frames[i])]
        where = f"StaticPrefList.yaml:{start + 1} {name}"
        if len(types) != 1 or len(values) != 1:
            raise Undecidable(f"{where}: {len(types)} types and {len(values)} values are active, not one of each")
        if " #" in values[0]:
            raise Undecidable(f"{where}: a value with a comment is not read")
        value = _literal(values[0], where)
        kind = _kind_of(types[0], where)
        if type(value) is not kind:
            raise Undecidable(f"{where}: a {kind.__name__} pref with the value {value!r}")
        found.append(value)
    return found


def _outside_strings(line: str) -> str:
    """`line` with the text of its double-quoted string literals taken out."""
    out, quote, escaped = [], False, False
    for c in line:
        if quote:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                quote = False
            continue
        if c == '"':
            quote = True
            continue
        out.append(c)
    return "".join(out)


@functools.lru_cache(maxsize=8)
def _comment_flags(text: str) -> List[bool]:
    """For each line of a .js text, whether it starts inside a block comment."""
    flags: List[bool] = []
    in_block_comment = False
    for line in text.split("\n"):
        flags.append(in_block_comment)
        outside = _outside_strings(line)  # a `/*` inside a string is a URL pattern, not a comment (`https://*`)
        if "/*" in outside and "*/" not in outside.split("/*", 1)[1]:
            in_block_comment = True
        elif in_block_comment and "*/" in line:
            in_block_comment = False
    return flags


def _from_js(text: str, name: str, label: str) -> List[Any]:
    lines, frames = _lines_with_frames(text)
    flags = _comment_flags(text)
    pattern = re.compile(r'^\s*(?:sticky_)?pref\(\s*"%s"\s*,\s*(.*?)\s*\)\s*;' % re.escape(name))
    quoted = f'"{name}"'
    found: List[Any] = []
    for number, line in enumerate(lines, 1):
        if quoted not in line:
            continue
        m = pattern.match(line)
        if not m:
            if re.match(r"^\s*(sticky_)?pref\(", line):
                raise Undecidable(f"{label}:{number}: a pref line that is not read: {line.strip()!r}")
            continue
        if flags[number - 1]:
            raise Undecidable(f"{label}:{number}: the line is inside a block comment")
        if _active(frames[number - 1]):
            found.append(_literal(m.group(1), f"{label}:{number}"))
    return found


def default_value(name: str, static_list: str, all_js: str, firefox_js: str) -> Any:
    """The default-branch value of `name` in a release build of Firefox on Windows, or Undecidable."""
    found: List[Tuple[str, Any]] = []
    found += [("StaticPrefList.yaml", v) for v in _from_static_list(static_list, name)]
    found += [("all.js", v) for v in _from_js(all_js, name, "all.js")]
    found += [("firefox.js", v) for v in _from_js(firefox_js, name, "firefox.js")]
    if not found:
        raise Undecidable(f"{name}: no active definition in StaticPrefList.yaml, all.js or firefox.js")
    # The later definition overrides the earlier one: static prefs are initialised first "so that the latter will
    # override the former" (modules/libpref/Preferences.cpp:6062-6064), then greprefs.js (all.js), then
    # defaults/preferences (firefox.js) (:6066-6089); within a file, the later line wins.
    return found[-1][1]
