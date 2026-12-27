#!/usr/bin/env python3
"""What a page reads differently between two captures: one leaf per line, `old -> new`.

    python scripts/retail/capture_diff.py OLD NEW

OLD and NEW are each the raw result of a run (raw/dpr1.json of the artifact of retail-capture), an items.json, or a
capture directory. A port compares the run of the release it leaves with the run of the release it goes to, made with
the same page on the same kind of runner; a public capture holds only what a generator reads, so the raw results are
the ones that show everything. Exit status: 0 when nothing differs, 1 when something does, 2 when a file is not a
capture.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ABSENT = "<absent>"
WIDTH = 120


def load(path: Path) -> Dict[str, Any]:
    """The items of a capture, from a raw result, an items.json or the directory that holds one."""
    path = Path(path)
    if path.is_dir():
        path = path / "items.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and isinstance(doc.get("items"), dict):
        doc = doc["items"]
    if not isinstance(doc, dict) or not doc:
        raise ValueError(f"{path} holds no items")
    return doc


def differences(old: Any, new: Any, path: str = "") -> List[tuple]:
    """(path, old, new) for every leaf that differs. Objects are walked key by key and lists of one length item by
    item; a list whose length changed is one difference, so that an added name does not shift every later line."""
    if isinstance(old, dict) and isinstance(new, dict):
        keys = list(old) + [k for k in new if k not in old]
        return [d for k in keys
                for d in differences(old.get(k, ABSENT), new.get(k, ABSENT), f"{path}|{k}" if path else k)]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [d for i, (a, b) in enumerate(zip(old, new)) for d in differences(a, b, f"{path}[{i}]")]
    if type(old) is type(new) and old == new:
        return []
    if isinstance(old, list) and isinstance(new, list):
        gone = [x for x in old if x not in new]
        added = [x for x in new if x not in old]
        return [(path, {"length": len(old), "only_old": gone}, {"length": len(new), "only_new": added})]
    return [(path, old, new)]


def _short(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=True, sort_keys=True)
    return text if len(text) <= WIDTH else text[:WIDTH] + "..."


def line(path: str, old: Any, new: Any) -> str:
    """One difference. Two long strings (a canvas read, the bytes of a stream) usually start alike, so they are shown
    at the first character where they part."""
    if isinstance(old, str) and isinstance(new, str) and max(len(old), len(new)) > WIDTH // 2:
        at = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
        start = max(0, at - 10)
        return (f"{path}: length {len(old)} -> {len(new)}, first difference at {at}: "
                f"{_short(old[start:at + 30])} -> {_short(new[start:at + 30])}")
    return f"{path}: {_short(old)} -> {_short(new)}"


def families(found: List[tuple]) -> List[str]:
    """The differences counted by the first two parts of the item key (surface.audio, control.composite)."""
    items: Dict[str, set] = {}
    for path, _old, _new in found:
        item = path.split("|")[0]
        items.setdefault(".".join(item.split(".")[:2]), set()).add(item)
    return [f"  {family}: {len(named)} item(s)" for family, named in sorted(items.items())]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="capture_diff.py")
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args(argv)
    try:
        old, new = load(args.old), load(args.new)
    except (OSError, ValueError) as exc:
        print(f"capture_diff: {exc}", file=sys.stderr)
        return 2
    found = differences(old, new)
    print(f"{len(set(old) | set(new))} items, {len(found)} differences")
    for text in families(found):
        print(text)
    for difference in found:
        print(line(*difference))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
