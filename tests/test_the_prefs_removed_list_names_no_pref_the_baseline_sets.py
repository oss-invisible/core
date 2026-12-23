"""The "Removed here" list in prefs.py names only prefs the baseline leaves to Gecko's default.

prefs.py carries a comment that lists the prefs which were REMOVED from the baseline on purpose, so that Gecko's own default (a retail
Firefox's value) holds. A name on that list that the baseline in fact sets is a lie to the next reader: they will trust the list, take the
pref for inherited, and either "restore" it or reason about the profile as if the pref were not ours. This was the case for
browser.safebrowsing.downloads.remote.enabled, which the list named while the baseline sets it to false (the exception written just below).

The test reads the comment itself, expands its brace groups into full pref names and holds every name out of the baseline the code
builds. It names no pref in particular, so a pref added to the baseline later, or a name added to the list later, is caught the same way.
"""
import re
from pathlib import Path

import invisible_core.prefs as prefs
from invisible_core._fpforge import generate_profile
from invisible_core._fpforge.declare import Pref

_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


def _removed_block():
    lines = Path(prefs.__file__).read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if "Removed here:" in line)
    text = []
    for at, line in enumerate(lines[start:], start):
        body = line.strip()
        assert body.startswith("#"), "the 'Removed here' block ended without its closing sentence: " + body
        body = body[1:].strip()
        assert body, "the 'Removed here' block ended at a blank comment line without its closing sentence"
        text.append(body)
        if body.endswith("."):
            after = lines[at + 1].strip() if at + 1 < len(lines) else None
            assert after == "#", (
                "a line of the 'Removed here' list ended with a full stop before the list's end, so the list would be read only in part: "
                "%r, then the next line %r (it must be the bare '#' line that closes the paragraph)" % (line, None if after is None else lines[at + 1])
            )
            break
    else:
        raise AssertionError("the 'Removed here' block has no closing sentence ending with a full stop")
    joined = " ".join(text)
    return joined.split("Removed here:", 1)[1].strip()[:-1]


def _split_outside_braces(text):
    parts, depth, current = [], 0, []
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            assert depth >= 0, "unbalanced braces in the 'Removed here' list: " + text
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    assert depth == 0, "unbalanced braces in the 'Removed here' list: " + text
    parts.append("".join(current))
    return [re.sub(r"\s+", "", part) for part in parts if part.strip()]


def _expand(item):
    open_at = item.find("{")
    if open_at < 0:
        return [item]
    depth = 0
    for i in range(open_at, len(item)):
        if item[i] == "{":
            depth += 1
        elif item[i] == "}":
            depth -= 1
            if depth == 0:
                close_at = i
                break
    head, inner, tail = item[:open_at], item[open_at + 1:close_at], item[close_at + 1:]
    names = []
    for choice in _split_outside_braces(inner):
        names.extend(_expand(head + choice + tail))
    return names


def test_the_removed_list_names_no_pref_the_baseline_sets():
    names = []
    for item in _split_outside_braces(_removed_block()):
        names.extend(_expand(item))
    assert names, "the 'Removed here' list expanded to no pref name"
    malformed = [n for n in names if not _NAME.match(n)]
    assert not malformed, "names in the 'Removed here' list that do not look like prefs: %s" % malformed
    # The baseline: the dict of prefs.py and the prefs the nodes declare.
    constants = {node.name for node in prefs.NODES if isinstance(node, Pref) and not node.parents}
    constants |= set(prefs.compose(prefs.NODES, generate_profile(42), asked=prefs.session.asked("en-US", "America/New_York")))
    set_by_baseline = sorted(n for n in names if n in prefs._BASELINE or n in constants)
    assert not set_by_baseline, (
        "the 'Removed here' list in prefs.py names prefs the baseline sets: %s. The list must name only prefs the baseline leaves to "
        "Gecko's default: fix the comment (take the name out of the list) or fix the baseline (take the pref out of it)." % set_by_baseline
    )
