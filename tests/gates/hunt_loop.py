"""HUNT ONLY (branch hunt/node-gate-timeout, never merged).

Runs the injected-page-surface gate N times with the same command as
tests/test_injected_page_surface.py (node -r hunt_preload.js, 120 s timeout),
each run with its own marks file. One JSON line per run goes to
<dir>/loop.jsonl, the summary to <dir>/loop-summary.json and to stdout.

Usage: python tests/gates/hunt_loop.py N     (dir: $HUNT_NODE_GATE_DIR or ./hunt-out)
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import statistics
import subprocess
import sys
import time

import invisible_core.juggler.injected as _injected

HERE = pathlib.Path(__file__).parent
GATE = HERE / "injected_page_surface.js"
PRELOAD = HERE / "hunt_preload.js"
BUNDLE = pathlib.Path(_injected.__file__).with_name("injected.js")


def main() -> int:
    n = int(sys.argv[1])
    node = shutil.which("node")
    assert node, "node is not on PATH"
    out = pathlib.Path(os.environ.get("HUNT_NODE_GATE_DIR") or "hunt-out") / "loop"
    out.mkdir(parents=True, exist_ok=True)
    durations, timeouts = [], 0
    with open(out / "loop.jsonl", "a", encoding="utf-8") as jl:
        for i in range(1, n + 1):
            marks = out / ("marks-loop-%d-%d.txt" % (os.getpid(), i))
            env = dict(os.environ, HUNT_MARKS=str(marks))
            started = time.monotonic()
            rc, timed_out = None, False
            try:
                done = subprocess.run([node, "-r", str(PRELOAD), str(GATE), str(BUNDLE)],
                                      capture_output=True, text=True, timeout=120, env=env)
                rc = done.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                timeouts += 1
            dur = time.monotonic() - started
            durations.append(dur)
            jl.write(json.dumps({"run": i, "duration": dur, "rc": rc,
                                 "timed_out": timed_out, "marks": str(marks)}) + "\n")
            jl.flush()
    summary = {"count": n, "timeouts": timeouts, "min": min(durations),
               "median": statistics.median(durations), "max": max(durations)}
    (out / "loop-summary.json").write_text(json.dumps(summary), encoding="utf-8")
    print(json.dumps(summary))
    return 1 if timeouts else 0


if __name__ == "__main__":
    sys.exit(main())
