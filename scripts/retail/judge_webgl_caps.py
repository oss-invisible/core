"""The verdict of the retail-webgl-caps workflow: one judge over the artifacts of the windows and linux jobs.

    python scripts/retail/judge_webgl_caps.py --in DIR

DIR holds the artifacts as `actions/download-artifact` lays them out: one folder per artifact,
`retail-webgl-caps-windows-<version>/` and `retail-webgl-caps-linux-<version>/`. It prints what the capture is for
(the WebGL2 answer of the plain Windows launch with its creation error, the gfxinfo statuses and the adapter, the
unmasked renderers) and is RED (exit 1) when

  * a folder, a file the jobs write, or the result of a launch is missing, a launch did not end with a result, or a
    process of the install folder was left;
  * on Windows, WebGL1 of the plain launch (a) answers differently from WebGL1 of the launch with
    `webgl.force-enabled` (a2): the preference must change no capability; or a has no WebGL1; or a2 has no WebGL2;
  * the gfxinfo file has no status for the WebGL2 and WebGL features;
  * on Linux, a launch (GLX, EGL) has no WebGL1 or no WebGL2 context, or its unmasked renderer is not llvmpipe.

Exit 0 is green, 1 is red, 2 is a use error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

FORMAT = "webgl-caps/1"
WINDOWS_PREFIX, LINUX_PREFIX = "retail-webgl-caps-windows-", "retail-webgl-caps-linux-"
COMMON_FILES = ("build.json", "meta.json")
WINDOWS_RESULTS = ("a", "gfxinfo", "a2")
LINUX_RESULTS = ("glx", "egl")
#: What a context answers, compared between launches: everything but the creation error of the canvas.
COMPARED = ("context", "parameters", "parameter_errors", "extensions", "extension_parameters", "extension_errors",
            "precisions", "attributes", "unmasked", "drawing_buffer")
MAX_DIFFS_SHOWN = 12


def _load(path: Path, problems: List[str]) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        problems.append(f"{path.parent.name}/{path.name} is missing")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        problems.append(f"{path.parent.name}/{path.name} is not JSON: {exc}")
        return None
    if not isinstance(data, dict):
        problems.append(f"{path.parent.name}/{path.name} is not a JSON object")
        return None
    return data


def find_dir(root: Path, prefix: str, problems: List[str]) -> Optional[Path]:
    found = sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith(prefix)) if root.is_dir() else []
    if len(found) != 1:
        problems.append(f"expected one artifact folder {prefix}<version> in {root.name}, found {[p.name for p in found]}")
        return None
    return found[0]


def check_launch(folder: Path, name: str, problems: List[str]) -> None:
    """launch-NAME.json: ended with a result, no process left."""
    record = _load(folder / f"launch-{name}.json", problems)
    if record is None:
        return
    if record.get("ended") != "result":
        problems.append(f"{folder.name}: launch {name} ended with {record.get('ended')!r}, not a result ({record.get('error')})")
    if record.get("processes_left") != 0:
        problems.append(f"{folder.name}: launch {name} left {record.get('processes_left')} processes of the install folder")


def load_caps(folder: Path, name: str, problems: List[str]) -> Optional[Dict[str, Any]]:
    """NAME.json of a page capture, with both contexts present as entries (a context that was refused is an entry too)."""
    data = _load(folder / f"{name}.json", problems)
    if data is None:
        return None
    contexts = data.get("contexts")
    if data.get("format") != FORMAT or not isinstance(contexts, dict) or set(contexts) != {"webgl", "webgl2"}:
        problems.append(f"{folder.name}/{name}.json is not a {FORMAT} result with a webgl and a webgl2 entry")
        return None
    return contexts


def view(context: Dict[str, Any]) -> Dict[str, Any]:
    return {k: context.get(k) for k in COMPARED}


def differences(first: Dict[str, Any], second: Dict[str, Any]) -> List[str]:
    """Where two context views differ: the field, and for a table the names whose values differ (one side may lack the name)."""
    out: List[str] = []
    for field in COMPARED:
        a, b = first.get(field), second.get(field)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            names = sorted(k for k in set(a) | set(b) if a.get(k, "<absent>") != b.get(k, "<absent>"))
            shown = ", ".join(names[:MAX_DIFFS_SHOWN]) + (f" and {len(names) - MAX_DIFFS_SHOWN} more" if len(names) > MAX_DIFFS_SHOWN else "")
            out.append(f"{field}: {shown}")
        else:
            out.append(f"{field}: {a!r} against {b!r}")
    return out


def renderer(context: Optional[Dict[str, Any]]) -> str:
    """The unmasked renderer of a context, or why there is none."""
    if not context or not context.get("context"):
        return "no context"
    unmasked = context.get("unmasked")
    return str(unmasked[1]) if isinstance(unmasked, list) and len(unmasked) == 2 else f"unmasked {unmasked!r}"


def describe_context(label: str, context: Optional[Dict[str, Any]]) -> str:
    if context is None:
        return f"{label}: not read"
    if not context.get("context"):
        return f"{label}: getContext returned null, statusMessage {context.get('creation_errors')!r}, thrown {context.get('thrown')!r}"
    return f"{label}: context made, unmasked renderer {renderer(context)!r}, {len(context.get('extensions') or [])} extensions"


def judge_windows(folder: Optional[Path], problems: List[str], lines: List[str]) -> None:
    if folder is None:
        return
    for name in COMMON_FILES:
        _load(folder / name, problems)
    for name in WINDOWS_RESULTS:
        check_launch(folder, name, problems)
    a, a2 = load_caps(folder, "a", problems), load_caps(folder, "a2", problems)
    lines.append("windows (ANGLE on WARP)")
    if a is not None:
        lines.append("  " + describe_context("a   (plain)     webgl2", a["webgl2"]))
        lines.append("  " + describe_context("a   (plain)     webgl1", a["webgl"]))
        if not a["webgl"].get("context"):
            problems.append("windows: the plain launch (a) has no WebGL1 context: there is no reference to compare")
    if a2 is not None:
        lines.append("  " + describe_context("a2  (force)     webgl2", a2["webgl2"]))
        lines.append("  " + describe_context("a2  (force)     webgl1", a2["webgl"]))
        if not a2["webgl2"].get("context"):
            problems.append("windows: the launch with webgl.force-enabled (a2) has no WebGL2 context: "
                            f"statusMessage {a2['webgl2'].get('creation_errors')!r}")
    if a is not None and a2 is not None:
        diff = differences(view(a["webgl"]), view(a2["webgl"]))
        if diff:
            problems.append("windows: WebGL1 of a differs from WebGL1 of a2 (webgl.force-enabled must change no capability): " + "; ".join(diff))
        else:
            lines.append("  WebGL1 of a equals WebGL1 of a2: the preference changes no capability")
    info = _load(folder / "gfxinfo.json", problems)
    if info is not None:
        features = info.get("features") if isinstance(info.get("features"), dict) else {}
        for name in ("WEBGL2", "WEBGL", "WEBGL_ANGLE", "WEBGL_OPENGL"):
            row = features.get(name)
            if isinstance(row, dict) and "status" in row:
                lines.append(f"  gfxinfo FEATURE_{name}: {row['status']} (number {row.get('status_number')}), failureId {row.get('failure_id')!r}, "
                             f"suggested driver {row.get('suggested_driver_version')!r}")
            elif name in ("WEBGL2", "WEBGL"):
                problems.append(f"windows: gfxinfo.json has no status for FEATURE_{name}: {row!r}")
        adapter = info.get("adapter") if isinstance(info.get("adapter"), dict) else {}
        lines.append("  adapter: vendor {} device {} driver {} description {!r}".format(
            adapter.get("adapterVendorID"), adapter.get("adapterDeviceID"), adapter.get("adapterDriverVersion"), adapter.get("adapterDescription")))


def judge_linux(folder: Optional[Path], problems: List[str], lines: List[str]) -> None:
    if folder is None:
        return
    for name in COMMON_FILES:
        _load(folder / name, problems)
    lines.append("linux (Mesa llvmpipe)")
    for name in LINUX_RESULTS:
        check_launch(folder, name, problems)
        caps = load_caps(folder, name, problems)
        if caps is None:
            continue
        for key, label in (("webgl", "webgl1"), ("webgl2", "webgl2")):
            lines.append("  " + describe_context(f"{name:<3} {label}", caps[key]))
            if not caps[key].get("context"):
                problems.append(f"linux: launch {name} has no {label} context: statusMessage {caps[key].get('creation_errors')!r}")
            elif "llvmpipe" not in renderer(caps[key]).lower():
                problems.append(f"linux: launch {name} {label} renders with {renderer(caps[key])!r}, not llvmpipe")


def judge(root: Path) -> Tuple[List[str], List[str]]:
    """(problems, report lines) of the artifacts under `root`."""
    problems: List[str] = []
    lines: List[str] = []
    judge_windows(find_dir(root, WINDOWS_PREFIX, problems), problems, lines)
    judge_linux(find_dir(root, LINUX_PREFIX, problems), problems, lines)
    return problems, lines


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="root", type=Path, required=True)
    args = ap.parse_args(argv)
    if not args.root.is_dir():
        print(f"judge_webgl_caps: {args.root} is not a folder", file=sys.stderr)
        return 2
    problems, lines = judge(args.root)
    print("\n".join(lines))
    if problems:
        print("\nRED:\n" + "\n".join(f"  - {p}" for p in problems))
        return 1
    print("\nGREEN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
