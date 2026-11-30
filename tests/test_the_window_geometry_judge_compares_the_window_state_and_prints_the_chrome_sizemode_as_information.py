"""The judge's a/b comparison judges the window state; the chrome's `sizemode` attribute is information (no browser, no Windows).

Run 46532461607: at the scales 1 and 1.25 launch b's `maximized` step kept the chrome's `sizemode` attribute at `normal` while the window state
was maximized. A page cannot read the attribute; it is what the window IS that is judged (`windowState`, `maximized`, the rects). Held here:
  * two launches that differ only in chrome.sizemode (in any compared step) and in `sizemode_settled` are not red, and the difference is printed on
    lines marked "(information, not judged)";
  * two launches that differ in the window state, in `maximized` or in `settled` are red;
  * the `maximized` step's `settled` describes the window (its state is maximized and it did not change for a second), whatever the attribute does.
"""
from __future__ import annotations

import copy

import pytest

from _retail_scripts import load_window_geometry
from test_the_window_geometry_judge_compares_with_the_core_table import evaluate, two_launches

pytestmark = pytest.mark.unit

judge = load_window_geometry("judge")


def pair():
    a, b = two_launches(1.25)
    for run in (a, b):
        run["steps"]["maximized"]["sizemode_settled"] = True
    return a, b


def info_lines(result):
    return [line for line in result["lines"] if "information, not judged" in line]


def test_two_launches_that_differ_only_in_the_chrome_sizemode_and_sizemode_settled_are_not_red_and_the_difference_is_printed():
    a, b = pair()
    b["steps"]["maximized"]["chrome"]["sizemode"] = "normal"
    b["steps"]["maximized"]["sizemode_settled"] = False
    b["steps"]["fullscreen_max_in"]["chrome"]["sizemode"] = "normal"
    result = evaluate([a, b])
    assert not result["red"], result["problems"]
    header = info_lines(result)
    assert len(header) == 1 and "3 difference(s) in the chrome's sizemode attribute and sizemode_settled (information, not judged" in header[0]
    assert "    fullscreen_max_in.chrome.sizemode: 'maximized' vs 'normal'" in result["lines"]
    assert "    maximized.chrome.sizemode: 'maximized' vs 'normal'" in result["lines"] and "    maximized.sizemode_settled: True vs False" in result["lines"]


def test_two_launches_that_agree_print_a_line_with_no_difference_and_the_judged_comparison_ignores_the_two_keys():
    a, b = pair()
    result = evaluate([a, b])
    assert not result["red"] and "0 difference(s) in the chrome's sizemode attribute" in info_lines(result)[0]
    a["steps"]["maximized"]["chrome"]["sizemode"] = "normal"
    assert judge.differences(judge.core_steps_of(a), judge.core_steps_of(b)) == [], "left out of the judged comparison"
    assert judge.sizemode_differences(a, b) == [("maximized.chrome.sizemode", "normal", "maximized")]


@pytest.mark.parametrize("change", [
    lambda step: step["chrome"].update(windowState=3), lambda step: step["chrome"].update(maximized=False),
    lambda step: step.update(settled=False), lambda step: step["native"].update(window_rect=[0, 0, 10, 10])],
    ids=["windowState", "maximized", "settled", "window rect"])
def test_two_launches_that_differ_in_the_window_state_the_maximized_flag_settled_or_the_rect_are_red(change):
    a, b = pair()
    change(b["steps"]["maximized"])
    result = evaluate([a, b])
    assert result["red"] and any("launch a and b differ" in p for p in result["problems"]), result["problems"]


def test_a_difference_in_the_window_state_is_red_even_when_the_sizemode_differs_too():
    a, b = pair()
    b["steps"]["maximized"]["chrome"].update(sizemode="normal", windowState=3)
    result = evaluate([a, b])
    assert result["red"] and any("maximized.chrome.windowState" in line for line in result["lines"])


def test_the_judged_steps_are_not_changed_in_place_by_leaving_the_two_keys_out():
    a, b = pair()
    before = copy.deepcopy(a)
    judge.core_steps_of(a)
    evaluate([a, b])
    assert a["steps"]["maximized"]["chrome"]["sizemode"] == before["steps"]["maximized"]["chrome"]["sizemode"] and "sizemode_settled" in a["steps"]["maximized"]
