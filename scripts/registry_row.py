"""Write new rows into a regression registry, in the place of their test file and never at the end.

Every PR used to append its row at the end of the same file, so the second PR to merge always conflicted and ran its round again. The order of
the rows is read by no judge; ``ci_regressions.py check`` only refuses a new row appended where it does not belong (``place``).

    python -I scripts/registry_row.py <registry.json> <rows.json> [--write]
    python -I scripts/registry_row.py <registry.json> - --move <test id> [--write]

rows.json is one row or a list of rows. ``--move`` takes out the row of that test and writes it back in its place. Without ``--write`` it only says
where the row would go. The text of the other rows does not change (apart from the commas beside the new one).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_regressions import place  # noqa: E402


def _spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of every object of the array, on the text."""
    decoder, at, spans = json.JSONDecoder(), text.index("[") + 1, []
    while True:
        while text[at] in " \r\n\t,":
            at += 1
        if text[at] == "]":
            return spans
        end = decoder.raw_decode(text, at)[1]
        spans.append((at, end))
        at = end


def _canonical(text: str, rows: list[dict]) -> bool:
    return json.dumps(rows, indent=1, ensure_ascii=False) + "\n" == text.replace("\r\n", "\n")


def _dump(rows: list[dict], newline: str) -> str:
    return (json.dumps(rows, indent=1, ensure_ascii=False) + "\n").replace("\n", newline)


def put(text: str, new: dict) -> tuple[str, int]:
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = json.loads(text)
    if any(r["test"] == new["test"] and r.get("fix") == new.get("fix") for r in rows):
        raise SystemExit("the row is already there: %s" % new["test"])
    where = place(rows, new)
    if _canonical(text, rows):
        rows.insert(where, new)
        return _dump(rows, newline), where
    spans = _spans(text)
    start, end = spans[max(where - 1, 0)]
    margin = text[text.rfind("\n", 0, start) + 1:start]
    neighbour = text[start:end].split("\n")
    second = neighbour[1] if len(neighbour) > 1 else margin + " "
    step = len(second) - len(second.lstrip(" ")) - len(margin)
    body = (newline + margin).join(json.dumps(new, indent=max(step, 1), ensure_ascii=False).split("\n"))
    if where == 0:
        return text[:spans[0][0]] + body + "," + newline + margin + text[spans[0][0]:], where
    at = spans[where - 1][1]
    return text[:at] + "," + newline + margin + body + text[at:], where


def take(text: str, test: str) -> tuple[str, dict]:
    rows = json.loads(text)
    which = [i for i, r in enumerate(rows) if r["test"] == test]
    if len(which) != 1:
        raise SystemExit("rows with that test: %d (exactly one is needed)" % len(which))
    index = which[0]
    if _canonical(text, rows):
        row = rows.pop(index)
        return _dump(rows, "\r\n" if "\r\n" in text else "\n"), row
    spans = _spans(text)
    if index:
        return text[:spans[index - 1][1]] + text[spans[index][1]:], rows[index]
    return text[:spans[0][0]] + text[spans[1][0]:], rows[index]


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    move = None
    if "--move" in argv:
        move = argv[argv.index("--move") + 1]
        args.remove(move)
    registry = Path(args[0])
    text = registry.read_bytes().decode("utf-8")
    before = json.loads(text)
    if move:
        text, row = take(text, move)
        new = [row]
    else:
        loaded = json.loads(Path(args[1]).read_text(encoding="utf-8"))
        new = loaded if isinstance(loaded, list) else [loaded]
    for row in new:
        text, where = put(text, row)
        rows = json.loads(text)
        print("place %d of %d, after %s: %s" % (where, len(rows), rows[where - 1]["test"] if where else "(first)", row["test"]))
    expected = sorted(json.dumps(r, sort_keys=True) for r in before + ([] if move else new))
    assert sorted(json.dumps(r, sort_keys=True) for r in json.loads(text)) == expected, "the rows are not those of before plus the new ones"
    if "--write" in argv:
        registry.write_bytes(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
