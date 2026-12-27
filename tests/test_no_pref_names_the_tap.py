"""The network tap has no switch in the core: no session sets a `juggler.nettap*` pref.

The engine reads one pref of that family, `juggler.nettap.shadowFile`: with it, the tap writes its records to that file for a comparison a test
runs, and JavaScript stays the one that speaks to the client. A session of a user must never set it, and there is nothing else to set: the tap is
how the engine listens to the network, not an option.

Every emitted pref is scanned, in every shape of session the public composition builds, and so is the text of the package. The negative controls
are a prefs dict and a source file that do name the tap, and the composition itself with the baseline made to name it.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import invisible_core
from invisible_core import prefs as prefs_module
from invisible_core._fpforge import generate_profile
from invisible_core.prefs import compose_session_prefs

pytestmark = pytest.mark.unit

TAP = "juggler.nettap"
SHADOW = TAP + ".shadowFile"
SEEDS = (1, 2, 3, 42, 777, 123456)
SHAPES = (
    {},
    {"virtual_display": True},
    {"humanize": True, "survive_hard_kill": True},
    {"proxy": {"server": "socks5://198.51.100.9:1080", "username": "u", "password": "p"}},
)
PACKAGE = Path(invisible_core.__file__).resolve().parent


def emitted(seed: int, **kw) -> dict:
    return dict(compose_session_prefs(
        generate_profile(seed), locale="en-US", timezone="America/New_York", **kw).prefs)


def tap_prefs(prefs: dict) -> list[str]:
    """The names in `prefs` that belong to the tap."""
    return sorted(key for key in prefs if key.startswith(TAP))


def naming_the_tap(root: Path) -> list[str]:
    """The files under `root` that can set a pref and name the tap, relative to it."""
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.suffix in (".py", ".js", ".json") and TAP in path.read_text(encoding="utf-8", errors="replace")
    )


@pytest.mark.parametrize("flags", SHAPES, ids=lambda f: ",".join(f) or "plain")
@pytest.mark.parametrize("seed", SEEDS)
def test_no_emitted_pref_names_the_tap(seed, flags):
    assert tap_prefs(emitted(seed, **flags)) == []


def test_no_file_of_the_package_names_the_tap():
    assert (PACKAGE / "prefs" / "__init__.py").is_file()
    assert naming_the_tap(PACKAGE) == []


def test_the_scan_sees_the_shadow_file():
    assert tap_prefs({SHADOW: "x", "juggler.other": 1}) == [SHADOW]


def test_the_text_scan_sees_a_file_that_names_the_tap(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "launch.py").write_text(f'PREFS = {{"{SHADOW}": "x"}}\n', encoding="utf-8")
    (tmp_path / "other.py").write_text('PREFS = {"juggler.other": 1}\n', encoding="utf-8")
    assert naming_the_tap(tmp_path) == ["sub/launch.py"]


def test_the_composition_goes_red_when_the_baseline_names_the_tap(monkeypatch):
    monkeypatch.setitem(prefs_module._BASELINE, SHADOW, "x")
    assert tap_prefs(emitted(1)) == [SHADOW]
