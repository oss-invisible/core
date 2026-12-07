"""What the `drag` step keeps of a drag, from the events the pages heard (pure: no browser, no Windows).

The pages (drag.html, drag_frame.html) record every drag event their document hears, in window.__events: for each of dragstart, drag,
dragenter, dragover, dragleave, drop and dragend, after the page's own handlers, the fields of FIELDS. `summary` is what one drag leaves,
the same shape the wrapper's twin test keeps: for each document (the top one, where the drag starts and ends and a drop can land, and the
frame of another site) the events that happen once or a few times whole, in the order the page heard them, and for `drag` and `dragover`,
which repeat with every mouse move and every timer tick, their count, their first and last event and the ids they were dispatched at;
`end_minus_last` is dragend's client point less the last drag's, in the top document; `screen_origin` is screen minus client of the first
event of the top document, and `rel` of each event is its own screen minus client less that origin (0 in the top document, the frame's
place in it for an event of the frame). Printed and compared a with b, never judged on the values.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

#: The events of a drag, in the order a drag starts, goes over and ends.
TYPES = ("dragstart", "drag", "dragenter", "dragover", "dragleave", "drop", "dragend")
#: Events that repeat (every mouse move, every timer tick): the summary keeps their count, their first and last event.
REPEATED = ("drag", "dragover")
#: What the page keeps of each event: its type; the id of its target (`at`) and of the element under its client point (`under`); the
#: client and screen points; buttons; mozInputSource (`input`); dataTransfer.types, effectAllowed (`allowed`), dropEffect (`effect`),
#: mozUserCancelled (`cancelled`); whether mozSourceNode is null (`source_null`); isTrusted.
FIELDS = ("type", "at", "under", "cx", "cy", "sx", "sy", "buttons", "input", "types", "allowed", "effect", "cancelled", "source_null", "trusted")


def _event(raw: Dict[str, Any], origin: Optional[List[float]]) -> Dict[str, Any]:
    missing = [f for f in FIELDS if f not in raw]
    if missing:
        raise ValueError("a drag event the page recorded has no %s: %r" % (", ".join(missing), raw))
    out = {f: raw[f] for f in FIELDS}
    out["rel"] = None if origin is None else [raw["sx"] - raw["cx"] - origin[0], raw["sy"] - raw["cy"] - origin[1]]
    return out


def _document(events: List[Dict[str, Any]], origin: Optional[List[float]]) -> Dict[str, Any]:
    once = [_event(e, origin) for e in events if e.get("type") not in REPEATED]
    repeated: Dict[str, Any] = {}
    for kind in REPEATED:
        of_kind = [_event(e, origin) for e in events if e.get("type") == kind]
        repeated[kind] = ({"count": len(of_kind), "first": of_kind[0], "last": of_kind[-1], "at": sorted({str(e["at"]) for e in of_kind})}
                          if of_kind else {"count": 0})
    return {"once": once, "repeated": repeated}


def summary(top_events: List[Dict[str, Any]], frame_events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """What one drag leaves: both documents' events, the end point less the last drag point, and the origin of the screen points."""
    origin = [top_events[0]["sx"] - top_events[0]["cx"], top_events[0]["sy"] - top_events[0]["cy"]] if top_events else None
    drags = [e for e in top_events if e.get("type") == "drag"]
    ends = [e for e in top_events if e.get("type") == "dragend"]
    last, end = (drags[-1] if drags else None), (ends[-1] if ends else None)
    return {"top": _document(top_events, origin), "frame": _document(frame_events, origin),
            "end_minus_last": [end["cx"] - last["cx"], end["cy"] - last["cy"]] if (end and last) else None,
            "screen_origin": origin}


def heard(events: List[Dict[str, Any]]) -> List[str]:
    """The event types a document heard, each once, in the order of TYPES."""
    seen = {e.get("type") for e in events}
    return [t for t in TYPES if t in seen]


def out_of_process(processes: Dict[str, Any]) -> Optional[bool]:
    """Whether the frame is in another process than the top document, from the chrome's reading of both (`top` and `frame`, each with
    `pid` and `remoteType`); None when either is unknown."""
    top, frame = (processes or {}).get("top") or {}, (processes or {}).get("frame") or {}
    if top.get("pid") is None or frame.get("pid") is None:
        return None
    return top["pid"] != frame["pid"]
