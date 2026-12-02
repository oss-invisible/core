"""The seven LookAndFeel integers the core declares are the ones the Windows code of the pinned engine gives (e2e: it reads the engine's source tree).

`tests/test_prefs_sections.py` holds the unit tests (every persona declares each of the seven, with the value and the type). This one ties the
VALUES to their source: it reads, from the engine tree the seal pins, the cases of the Windows `nsLookAndFeel::NativeGetInt`, the enum they name
(`eScrollArrowStyle_Single` is computed from the two constants it ORs, never typed), the absence of a Windows case for the caret ratio and the
default that then answers, and that `nsXPLookAndFeel` reads each pref name.

It never skips: it is an `e2e` test (the default selection deselects it) that the `branding-is-retail` job of `.github/workflows/ci.yml` runs with
the engine tree it has just rebuilt at the sealed commit (`STEALTH_FIREFOX_SRC`, `STEALTH_FIREFOX_COMMIT=HEAD`). Without that tree it FAILS, naming
the variable: a job that was meant to run it must not be green by not running it.

Run: STEALTH_FIREFOX_SRC=<engine tree> STEALTH_FIREFOX_COMMIT=HEAD pytest tests/test_the_look_and_feel_integers_are_the_windows_code_of_the_engine_e2e.py -m e2e
"""
from __future__ import annotations

import re

import pytest

from _engine_source import EngineSource
from test_prefs_sections import WINDOWS_LOOK_AND_FEEL

pytestmark = pytest.mark.e2e


def _windows_int_answers(source: str) -> dict:
    """`IntID` name -> the expression of its `aResult = ...;` in `nsLookAndFeel::NativeGetInt` of the Windows build."""
    body = source[source.index("nsLookAndFeel::NativeGetInt"):source.index("nsLookAndFeel::NativeGetFloat")]
    answers = {}
    for labels, expression in re.findall(r"((?:\s*case IntID::\w+:)+)\s*aResult\s*=\s*([^;]+);", body):
        for label in re.findall(r"IntID::(\w+)", labels):
            answers[label] = " ".join(expression.split())
    return answers


def _scroll_arrow_style_single(header: str) -> int:
    """The value of `eScrollArrowStyle_Single`, computed from the two enums of LookAndFeel.h that it ORs."""
    def constant(name):
        return int(re.search(r"\b%s\s*=\s*(0x[0-9a-fA-F]+|\d+)" % name, header).group(1), 0)

    wanted = re.search(r"eScrollArrowStyle_Single\s*=\s*([\w\s|]+?),?\s*//", header + "//").group(1)
    value = 0
    for part in wanted.split("|"):
        value |= constant(part.strip())
    return value


def test_the_values_are_the_ones_the_windows_code_of_the_pinned_engine_gives():
    """Read from the engine's source at the commit the seal pins, not remembered: the cases of the Windows
    `NativeGetInt`, the enum they name, the absence of a Windows case for the caret ratio and the default that then answers."""
    engine = EngineSource.pinned()
    assert engine.unavailable() is None, (
        "this test reads the engine's source and cannot skip: set STEALTH_FIREFOX_SRC (and STEALTH_FIREFOX_COMMIT=HEAD for a tree at the sealed commit): %s"
        % engine.unavailable())
    windows = engine.show("widget/windows/nsLookAndFeel.cpp")
    header = engine.show("widget/LookAndFeel.h")
    caret = engine.show("layout/base/nsCaret.cpp")
    readers = engine.show("widget/nsXPLookAndFeel.cpp")
    assert windows and header and caret and readers, "the engine's files are not at that commit"
    answers = _windows_int_answers(windows)
    want = {
        "ScrollArrowStyle": _scroll_arrow_style_single(header),
        "ScrollButtonLeftMouseButtonAction": 0,
        "ScrollButtonMiddleMouseButtonAction": 3,
        "ScrollButtonRightMouseButtonAction": 3,
        "ScrollbarButtonAutoRepeatBehavior": 0,
        "AllowOverlayScrollbarsOverlap": 0,
    }
    declared = {"ScrollArrowStyle": "ui.scrollArrowStyle", "ScrollButtonLeftMouseButtonAction": "ui.scrollButtonLeftMouseButtonAction",
                "ScrollButtonMiddleMouseButtonAction": "ui.scrollButtonMiddleMouseButtonAction",
                "ScrollButtonRightMouseButtonAction": "ui.scrollButtonRightMouseButtonAction",
                "ScrollbarButtonAutoRepeatBehavior": "ui.scrollbarButtonAutoRepeatBehavior",
                "AllowOverlayScrollbarsOverlap": "ui.allowOverlayScrollbarsOverlap"}
    for label, number in want.items():
        expression = answers.get(label)
        assert expression is not None, "the Windows NativeGetInt has no case for %s" % label
        if expression.lstrip("-").isdigit():
            assert int(expression) == number, (label, expression, number)
        else:
            assert expression == "eScrollArrowStyle_Single", (label, expression)
        assert WINDOWS_LOOK_AND_FEEL[declared[label]][0] == number, (label, number)
        assert '"%s"' % declared[label] in readers, "nsXPLookAndFeel does not read %s" % declared[label]
    float_body = windows[windows.index("nsLookAndFeel::NativeGetFloat"):]
    float_body = float_body[:float_body.index("\n}\n")]
    assert "CaretAspectRatio" not in float_body, "Windows now answers the caret ratio itself: read its value"
    assert re.search(r"GetFloat\(\s*LookAndFeel::FloatID::CaretAspectRatio,\s*0\.0f\)", caret), "the default of the caret ratio moved"
    assert '"ui.caretAspectRatio"' in readers
    assert WINDOWS_LOOK_AND_FEEL["ui.caretAspectRatio"][0] == 0
