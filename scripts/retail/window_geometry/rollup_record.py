"""What the `rollup` step keeps of a case, from the events the page heard and the popup states the chrome read (pure: no browser, no Windows).

The page (rollup.html) records, in window.__events, every pointerdown, mousedown, pointerup, mouseup, click, dblclick, auxclick, contextmenu,
focus, blur, change, input, wheel and scroll its window hears (capture phase), with the fields of FIELDS. The chrome reads the state of the
three popups a press can roll up (the select's dropdown, the datalist's autocomplete popup, the page context menu) at the moments of the
case, each stamped with `t_ms` (milliseconds since the action began). `summary` is what one case leaves: per event type its count, its
first timestamp (`first_ms`, milliseconds since the action began) and the id of its first target; the order the types were first heard in;
which popups were open at each moment, when the popup that was open before the action (`watch`) was no longer open, and whether it was open
again later (`reopened`); how far the page scrolled; which option the select ended on. Printed and compared a with b, never judged.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

#: The cases on rollup.html, in the order they run: (a) the select open and a press or release on or away from its anchor, (b) the datalist
#: open and a press on its input, (c) a wheel with a popup open, (d) a press on the second item of the open dropdown.
PAGE_CASES = ("a_center", "a_edge_out", "a_right", "a_dbl", "a_outside", "b_input", "b_toggle", "c_page", "c_anchor", "c_ctx", "d_item")
#: The case of the last step (`edge_probe`), not of the rollup's run: a press and release on the anchor's last device pixel inside it, after
#: which the rollup of the run of 46501618883 saw no input reach any page. It is a case of rollup.html (same points, same record fields).
EDGE_CASE = "a_edge_in"
#: The cases with the select in a frame of another site (rollup_cross.html, its frame rollup_frame.html), after the others: (f) the
#: select's dropdown opened by a real click on its anchor, then a press and release on the anchor's centre, on a point of the top document
#: outside the frame, a right press and release on the anchor, a double click on the anchor, and a press and release on the second item.
FRAME_CASES = ("f_center", "f_outside", "f_right", "f_dbl", "f_item")
#: Every case of the step, in the order it runs.
CASES = PAGE_CASES + FRAME_CASES
#: The events the page records.
TYPES = ("pointerdown", "mousedown", "pointerup", "mouseup", "click", "dblclick", "auxclick", "contextmenu", "focus", "blur", "change",
         "input", "wheel", "scroll")
#: What the page keeps of each event: its type; performance.now() (`t`); isTrusted (`trusted`); the id of its target (`at`); button, buttons,
#: detail; the client and screen points (null for an event that has none).
FIELDS = ("type", "t", "trusted", "at", "button", "buttons", "detail", "cx", "cy", "sx", "sy")
#: The popups the chrome reads, by the name they have here.
POPUPS = ("select", "autocomplete", "context")
#: What a popup's `state` says when it is showing or shown.
OPEN_STATES = ("open", "showing")


def is_open(state: Any) -> bool:
    return state in OPEN_STATES


def _check(event: Dict[str, Any]) -> Dict[str, Any]:
    missing = [f for f in FIELDS if f not in event]
    if missing:
        raise ValueError("a rollup event the page recorded has no %s: %r" % (", ".join(missing), event))
    return event


def event_counts(events: List[Dict[str, Any]], origin: float) -> Dict[str, Dict[str, Any]]:
    """For each type of TYPES: its count, the time of its first event less `origin` (None when there is none) and its first target."""
    out: Dict[str, Dict[str, Any]] = {}
    for kind in TYPES:
        of_kind = [_check(e) for e in events if e.get("type") == kind]
        out[kind] = ({"count": len(of_kind), "first_ms": round(of_kind[0]["t"] - origin, 1), "first_at": of_kind[0]["at"]} if of_kind
                     else {"count": 0, "first_ms": None, "first_at": None})
    return out


def order(events: List[Dict[str, Any]]) -> List[str]:
    """The event types in the order each was first heard."""
    seen: List[str] = []
    for event in events:
        if event.get("type") not in seen:
            seen.append(event["type"])
    return seen


def popups(states: Dict[str, Dict[str, Any]], watch: Optional[str]) -> Dict[str, Any]:
    """Which popups were open at each moment (`open`), the first moment, in time, at which the popup `watch` was no longer open
    (`closed_at`, None when it never closed) and whether it was open at a moment after that (`reopened`)."""
    moments = sorted(states.items(), key=lambda item: item[1].get("t_ms", 0))
    open_at = {name: [p for p in POPUPS if is_open(moment.get(p))] for name, moment in moments}
    closed_at, reopened = None, False
    for name, moment in moments:
        if watch is None:
            break
        if closed_at is None and not is_open(moment.get(watch)):
            closed_at = name
        elif closed_at is not None and is_open(moment.get(watch)):
            reopened = True
    return {"watch": watch, "open": open_at, "closed_at": closed_at, "reopened": reopened}


def scroll_delta(scroll: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """How far the page scrolled from `before`, at each reading after it (the readings are `after_50ms` and `after_1s`)."""
    if not scroll:
        return None
    return {k: scroll[k] - scroll["before"] for k in sorted(scroll) if k.startswith("after")}


def selection(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The option the select was on before the action and after it, and whether it changed."""
    if not before or not after:
        return None
    return {"before": before.get("selectedIndex"), "after": after.get("selectedIndex"), "value_after": after.get("value"),
            "changed": before.get("selectedIndex") != after.get("selectedIndex")}


def summary(events: List[Dict[str, Any]], states: Dict[str, Dict[str, Any]], watch: Optional[str], origin: float = 0.0,
            scroll: Optional[Dict[str, Any]] = None, before: Optional[Dict[str, Any]] = None,
            after: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What one case leaves: the events (count, first time, first target, order, whether all were trusted), the popups, the scroll
    and the selection."""
    return {"events": event_counts(events, origin), "order": order(events), "all_trusted": all(e.get("trusted") is True for e in events),
            "popups": popups(states, watch), "scroll_delta": scroll_delta(scroll), "selection": selection(before, after)}


def _heard(events: List[Dict[str, Any]], origin: float) -> Dict[str, Any]:
    return {"events": event_counts(events, origin), "order": order(events), "all_trusted": all(e.get("trusted") is True for e in events)}


def frame_summary(top_events: List[Dict[str, Any]], frame_events: List[Dict[str, Any]], states: Dict[str, Dict[str, Any]], watch: Optional[str],
                  top_before: Dict[str, Any], top_after: Dict[str, Any], frame_before: Dict[str, Any], frame_after: Dict[str, Any]) -> Dict[str, Any]:
    """What one case with the select in a frame of another site leaves: what the frame heard and what the top document heard (each as
    `summary` counts its events, with the times of each document less its own clock at the start: `now` of its state before), the popups,
    the option the select in the frame ends on, and which element each document had focused before and after."""
    return {"frame": _heard(frame_events, frame_before["now"]), "top": _heard(top_events, top_before["now"]),
            "popups": popups(states, watch), "selection": selection(frame_before, frame_after),
            "active": {"frame_before": frame_before.get("active"), "frame_after": frame_after.get("active"),
                       "top_before": top_before.get("active"), "top_after": top_after.get("active")}}
