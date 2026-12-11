"""Copy, without editing, the lines of a lab excerpt that a test needs, into the core's test data.

    python scripts/retail/import_nimbus_lab_lines.py <excerpt folder> <output .json> <pref> [<pref> ...]

The folder holds `excerpt.txt` (one line per match of a pattern over the mozlog files of a lab run: `<file>:<line>: <text>`)
and `meta.json` (the run id, the pattern, and the sha256 of every .gz that was read). This keeps the lines of the RETAIL arm
(files whose name starts with `mozlog-retail-`) that tell a pref changed at runtime (`nsHttpHandler::PrefsChanged
[pref=<name>]`), each with the sha256 of the .gz it came from as `meta.json` names it. Nothing is typed by hand: a pref
with no retail line is an error, not an empty list.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_LINE = re.compile(r"^(?P<file>.+?\.gz):(?P<line>\d+): (?P<text>.*)$")


def import_lines(folder: Path, prefs) -> dict:
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    sha_of = {f["file"]: f["sha256"] for f in meta["files_read"]}
    out = {"run_id": meta["run_id"], "excerpt_folder": folder.name, "lab": meta["lab"], "pattern": meta["pattern"],
           "date": meta["date"], "prefs": {}}
    for pref in prefs:
        needle = f"nsHttpHandler::PrefsChanged [pref={pref}]"
        kept = []
        for raw in (folder / "excerpt.txt").read_bytes().decode("utf-8").split("\n"):
            raw = raw.rstrip("\r")
            m = _LINE.match(raw)
            if not m or not m["file"].rsplit("/", 1)[-1].startswith("mozlog-retail-") or needle not in m["text"]:
                continue
            if m["file"] not in sha_of:
                raise SystemExit(f"{m['file']}: a line of the excerpt from a file meta.json does not list")
            kept.append({"file": m["file"], "line": int(m["line"]), "text": m["text"], "excerpt_line": raw,
                         "source_gz_sha256": sha_of[m["file"]]})
        if not kept:
            raise SystemExit(f"no retail line for {pref}: nothing to copy")
        out["prefs"][pref] = kept
    return out


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) < 3:
        print(__doc__)
        return 2
    data = import_lines(Path(args[0]), args[2:])
    Path(args[1]).write_bytes((json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print({p: len(v) for p, v in data["prefs"].items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
