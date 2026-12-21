"""The e2e stack watchdog survives a process whose threads churn frames, the load on which faulthandler's thread dump crashed the Windows e2e workers.

The child python runs this load: 32 threads that call a recursive function and start and join a short thread, over and over, so that frames
are created and freed all the time, while a watchdog dumps the stacks of every thread every millisecond.

* The old mechanism, ``faulthandler.dump_traceback_later(0.001, repeat=True)``, copies the frames of every thread without the GIL and crashes a child
  that churns frames, but by chance and not at a time one can wait for: since CPython 3.14.1 faulthandler checks that a frame or a code object is not
  invalid or freed (gh-140815, https://docs.python.org/3.14/whatsnew/changelog.html, section "Python 3.14.1 final", Library), and on round 50766050392 (Windows,
  3.14.11) the child lived 60 s and ended with status 0. A test that waits a fixed time for a crash CPython gives by chance is not a guard of ours, so it is not
  here: the rate of the crash by version of Python is a study, and the guard against arming that dump is ``tests/test_no_file_arms_a_gil_free_thread_dump.py``.
* The new watchdog (``invisible_core.testing.stack_watchdog``) at a period of 1 ms, on the same load, must let the child run for SURVIVAL_S = 6 s and end with status 0, with the file holding a dump of the threads for at least 20 dumps.

The child sets itself up not to leave a trace of its crash: on Windows the error mode without the crash box (no Windows Error Reporting dialog and no dump
in the LocalDumps folder of a job that keeps them), on Linux a core limit of 0.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SRC = Path(__file__).resolve().parent.parent / "src"
SURVIVAL_S = 6.0
THREADS = 32

CHILD = '''
import json, os, sys, threading, time

seconds, threads, src_dir, log_path = float(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4]
if sys.platform == "win32":
    import ctypes
    ctypes.windll.kernel32.SetErrorMode(0x8003)
else:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
sys.path.insert(0, src_dir)

stop = threading.Event()


def deep(n):
    if n == 0:
        return sum(i for i in range(5))
    return deep(n - 1) + 1


def churn():
    while not stop.is_set():
        deep(30)
        t = threading.Thread(target=deep, args=(10,))
        t.start()
        t.join()


class Sink:
    """Counts the dumps and keeps the first megabyte of them in the file: a dump every millisecond would fill a disk."""

    def __init__(self, path):
        self.file = open(path, "w", encoding="utf-8")
        self.kept = 0
        self.dumps = 0

    def write(self, text):
        self.dumps += text.count("Timeout (")
        if self.kept < 1000000:
            self.kept += self.file.write(text)

    def flush(self):
        self.file.flush()


import invisible_core.testing.stack_watchdog as dog
sink = Sink(log_path)
dog.arm("stress", 0.001, 0.001, file=sink)

workers = [threading.Thread(target=churn, daemon=True) for _ in range(threads)]
for w in workers:
    w.start()
time.sleep(seconds)
stop.set()
dog.cancel()
for w in workers:
    w.join()
print(json.dumps({"survived": True, "dumps": sink.dumps}))
'''


def _run(tmp_path: Path, seconds: float, timeout: float):
    script = tmp_path / "child.py"
    script.write_text(CHILD, encoding="utf-8")
    log = tmp_path / "dumps.log"
    done = subprocess.run([sys.executable, str(script), str(seconds), str(THREADS), str(SRC), str(log)], capture_output=True, text=True, timeout=timeout)
    return done, log


def test_the_stack_watchdog_survives_a_process_that_churns_frames(tmp_path):
    done, log = _run(tmp_path, SURVIVAL_S, SURVIVAL_S + 120)
    assert done.returncode == 0, "the child ended with status %s after at most %s s, stderr %r" % (done.returncode, SURVIVAL_S, done.stderr[-800:])
    result = json.loads(done.stdout)
    assert result["survived"] and result["dumps"] >= 20, result
    text = log.read_text(encoding="utf-8", errors="replace")
    assert "Timeout (" in text and "Thread 0x" in text and "in churn" in text
