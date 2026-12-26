"""Every table of the generator is what its script writes from its pinned source, byte for byte (#419).

A table edited by hand, a source changed without its tables written again, or a script that writes otherwise than its
tables say, fails here, on every system: the scripts write LF line ends, and git converts neither the tables nor the
sources (.gitattributes). mozilla_hardware.py (the GPU tables and the screens, which also reads the StatCounter file of
sources/), processor_threads.py, windows_version.py, audio_output.py, video_decode.py and platform_authenticator.py read files of the repository and run
into a temporary folder.
from_the_tables_of_main.py reads a commit of main, which
a shallow clone does not have: its tables are checked where the commit is there.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from invisible_core._fpforge.generate import TABLES

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
SCRIPTS = ROOT / "scripts" / "tables"


def _script(name):
    spec = importlib.util.spec_from_file_location(f"_tables_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _same(written: Path, kept: Path) -> None:
    assert written.read_bytes() == kept.read_bytes(), f"{kept.name} is not what its script writes"


@pytest.mark.parametrize("script, tables", [("mozilla_hardware", ("gpu_personas", "gpu_devices", "screens")),
                                            ("processor_threads", ("cpu_families", "threads")),
                                            ("windows_version", ("windows_versions",)),
                                            ("disk_volume", ("disk_sizes", "disk_reserved")),
                                            ("audio_output", ("audio_output_latency",)),
                                            ("video_decode", ("video_decode",)),
                                            ("platform_authenticator", ("platform_authenticator",)),
                                            ("uvpaa_time", ("uvpaa_first_ms", "uvpaa_ms")),
                                            ("speech_available_time", ("speech_available_first_ms",
                                                                       "speech_available_ms"))])
def test_a_table_is_what_its_script_writes(tmp_path, script, tables):
    """Known-bad: a weight of gpu_devices.json changed by hand, or the processors file changed without threads.json
    and cpu_families.json."""
    _script(script).write(tmp_path)
    for name in tables:
        _same(tmp_path / f"{name}.json", DATA / f"{name}.json")


def test_the_table_of_a_hidden_place_is_what_its_script_writes(tmp_path):
    """Known-bad: a weight of hidden_location.json changed by hand, or its figures changed without the table."""
    _script("hidden_location").write(tmp_path)
    _same(tmp_path / "hidden_location.json", DATA.parent / "exit" / "hidden_location.json")


def _sum_of_python_3_11(values, start=0):
    """The builtin sum before Python 3.12: left to right, with no compensation of the floats' rounding."""
    total = start
    for value in values:
        total = total + value
    return total


@pytest.mark.parametrize("script, tables", [("mozilla_hardware", ("gpu_personas", "gpu_devices", "screens")),
                                            ("processor_threads", ("cpu_families", "threads")),
                                            ("windows_version", ("windows_versions",)),
                                            ("disk_volume", ("disk_sizes", "disk_reserved")),
                                            ("audio_output", ("audio_output_latency",)),
                                            ("video_decode", ("video_decode",)),
                                            ("platform_authenticator", ("platform_authenticator",)),
                                            ("uvpaa_time", ("uvpaa_first_ms", "uvpaa_ms")),
                                            ("speech_available_time", ("speech_available_first_ms",
                                                                       "speech_available_ms"))])
def test_a_table_is_the_same_bytes_on_every_python(tmp_path, script, tables):
    """A sum of floats is not the same on every Python: 3.12 compensates it and 3.11 does not. A script computes with
    exact fractions, so the sum it is given changes nothing. Known-bad: the shares of the report added as floats,
    which gave two weights of gpu_personas.json another last digit on Python 3.11 than on 3.12."""
    module = _script(script)
    module.sum = _sum_of_python_3_11
    module.write(tmp_path)
    for name in tables:
        _same(tmp_path / f"{name}.json", DATA / f"{name}.json")


def test_the_tables_of_main_are_what_their_script_writes(tmp_path, monkeypatch):
    main = _script("from_the_tables_of_main")
    there = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{main.COMMIT}^{{commit}}"],
                           capture_output=True).returncode == 0
    if not there:
        why = f"commit {main.COMMIT} of main is not in this clone"
        if os.environ.get("GITHUB_ACTIONS") == "true":
            # A run of GitHub Actions checks out the whole history (`fetch-depth: 0`): a missing commit is a failure
            # there, because a control that skips is a control that is not run. A clone on a PC may skip.
            pytest.fail(why)
        pytest.skip(why)
    monkeypatch.setattr(main, "DATA", tmp_path)
    for step in ("media_enumeration", "browsing_history"):
        getattr(main, step)()
    for written in tmp_path.iterdir():
        _same(written, DATA / written.name)


def test_every_table_names_its_script_and_the_script_writes_it():
    """Known-bad: a table whose _meta names a script that is gone, or another script than the one that writes it."""
    for name, table in TABLES.items():
        script = ROOT / table.meta["script"]
        assert script.is_file(), (name, table.meta["script"])
        assert f'"{name}"' in script.read_text(encoding="utf-8") or f"{name}.json" in script.read_text(
            encoding="utf-8"), (name, table.meta["script"])


def test_the_sources_and_the_tables_have_lf_line_ends_in_every_checkout():
    """A table names the sha256 of its source, so the bytes are the same everywhere: LF as written, and no conversion
    by git (.gitattributes). Known-bad: a Windows checkout with core.autocrlf, which rewrote both with CRLF."""
    for path in sorted((SCRIPTS / "sources").glob("*.json")) + sorted(DATA.glob("*.json")) + sorted(DATA.parent.glob("exit/*.json")):
        assert b"\r\n" not in path.read_bytes(), path.name
        json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((SCRIPTS / "sources").glob("*.csv")):
        assert b"\r\n" not in path.read_bytes(), path.name
    rules = [line.split() for line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    for folder in ("src/invisible_core/data/machine/**", "src/invisible_core/data/exit/**", "scripts/tables/sources/**"):
        assert [folder, "-text"] in rules, folder
