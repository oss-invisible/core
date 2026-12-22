"""The fake clock of the download tests."""
from invisible_core import download


def _fake_clock(readings):
    """A monotonic() returning `readings` in order, ABSOLUTE seconds, holding
    the last one once they run out. Absolute rather than per-call increments:
    the first version accumulated, so the seconds a test asserted on were not
    the seconds it had written down, and the test failed against correct code."""
    state = {"i": 0}

    def clock():
        i = min(state["i"], len(readings) - 1)
        state["i"] = state["i"] + 1
        return float(readings[i])

    return clock


def fake_download_clock(monkeypatch, readings):
    monkeypatch.setattr(download.time, "monotonic", _fake_clock(readings))
