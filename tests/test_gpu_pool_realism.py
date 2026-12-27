"""No seed may draw a GPU that means "this machine has no GPU".

`ANGLE (Microsoft, Microsoft Basic Render Driver ...)` is the string Windows
reports when no display driver is installed - a VM or a bare server - and Mesa's
llvmpipe says the same on Linux. Advertising one as the machine's graphics card
is a datacenter tell, and detectors weigh it directly. A persona carries its
renderer and its getParameter values together, and a page cross-checks them, so
a persona is replaced whole, never renamed.

The pool of personas carries none, and no seed draws one: not over a sweep, and
not among the seeds written in the documentation, which are what anybody copying
it runs.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from invisible_core import get_default_stealth_prefs
from _gpu_prefs import gpu_of

pytestmark = pytest.mark.unit

_DATA = pathlib.Path(
    __import__("invisible_core").__file__).parent / "data" / "machine"

#: Strings that mean "no GPU driver" on some platform. llvmpipe/softpipe are
#: Mesa's rasterizers, SwiftShader is Google's, "Microsoft Basic Render Driver"
#: is the Windows one. VMware SVGA and virgl are VM display adapters, which say
#: the same thing one level out.
_SOFTWARE = re.compile(
    r"basic render|llvmpipe|softpipe|swiftshader|software rasteriz|"
    r"mesa offscreen|generic renderer|virgl|vmware svga",
    re.I,
)

#: How many seeds the sweep draws: a persona of 1.4% of seeds, one in a sweep of
#: 100, would have had a 1 in 4 chance of being missed.
_SWEEP = 1500


def _pool() -> dict:
    return json.loads((_DATA / "webgl_gpu_pool.json").read_text(encoding="utf-8"))


# ── the pool itself ────────────────────────────────────────────────────────

def test_the_windows_pool_carries_no_software_renderer():
    """The `win` list is the only one anything reads - see the unreachability
    test below - so this is the one that is live."""
    bad = [
        (i, e["prefs"]["zoom.stealth.webgl.renderer"])
        for i, e in enumerate(_pool()["win"])
        if _SOFTWARE.search(e["prefs"]["zoom.stealth.webgl.renderer"]
                            + " " + e.get("vendor", ""))
    ]
    assert not bad, f"software renderer(s) in the Windows persona pool: {bad}"


def test_the_pool_carries_no_weight():
    """The personas weigh by gpu_personas.json and the devices behind them by
    gpu_devices.json, each written by its script from its source (core-22). A
    weight or a device in the pool would be a second, unsourced one."""
    for os_key in ("win", "mac", "lin"):
        for i, e in enumerate(_pool()[os_key]):
            assert not {"prob", "device"} & set(e), (os_key, i)


def test_only_the_windows_pool_is_reachable():
    """The loader reads `read("webgl_gpu_pool")["win"]` and nothing else, since a
    session always claims Windows. This is the tripwire: the day someone wires up
    per-OS personas, it goes red, and the lists of the other systems need a table
    of weights with its source before anything draws from them.
    """
    from invisible_core import _webgl_personas

    source = pathlib.Path(_webgl_personas.__file__).read_text(encoding="utf-8")
    assert source.count('read("webgl_gpu_pool")') == 1 and 'read("webgl_gpu_pool")["win"]' in source, (
        "the persona loader no longer reads only the Windows pool. Before "
        "shipping per-OS personas, give the `mac` and `lin` lists their table "
        "of weights with its source, and check them for software renderers")


# ── and what a user actually gets ──────────────────────────────────────────

def test_no_seed_in_a_wide_sweep_draws_a_software_renderer(monkeypatch):
    """Through the real entry point, not by reading the JSON.

    The pool being clean and the sampler returning something clean are two
    different claims, and only the second is what a user sees.

    The exit is measured once and given to every seed. With no proxy it is the
    same for all of them and the GPU is not drawn from it, while measuring it
    again for each seed (refused by the suite, but only after the certificate
    bundle is loaded) was nearly all of the time of this test.
    """
    from invisible_core import _geo

    measure, measured = _geo.measure_exit, []

    def once(*args, **kwargs):
        if not measured:
            measured.append(measure(*args, **kwargs))
        return measured[0]

    monkeypatch.setattr(_geo, "measure_exit", once)
    drawn = {}
    for seed in range(_SWEEP):
        renderer = gpu_of(get_default_stealth_prefs(seed=seed, timezone="America/New_York", locale="en-US"))["renderer"]
        if _SOFTWARE.search(renderer):
            drawn[seed] = renderer
    assert not drawn, (
        f"{len(drawn)} of {_SWEEP} seeds draw a software renderer, e.g. "
        f"{sorted(drawn)[:5]}")


@pytest.mark.parametrize("seed", [42, 1, 0, 7, 123, 1234])
def test_the_seeds_that_appear_in_documentation_are_clean(seed):
    """42 is the one in the quickstart, and 42 was one of the 21. A pool
    constraint that only holds on average is no use to the reader who copies the
    example - they get the one draw everyone else can reproduce."""
    prefs = get_default_stealth_prefs(seed=seed, timezone="America/New_York", locale="en-US")
    renderer = gpu_of(prefs)["renderer"]
    assert renderer, f"seed {seed} produced no renderer at all"
    assert not _SOFTWARE.search(renderer), (
        f"seed {seed}, which appears in documentation, draws {renderer!r}")


def test_every_seed_written_into_the_packages_own_source_is_clean():
    """Finds the example seeds instead of trusting the list above to stay
    current. A new `seed=99` in a docstring is exactly how this recurs."""
    root = pathlib.Path(__import__("invisible_core").__file__).parent
    seeds = set()
    for path in list(root.rglob("*.py")):
        if "__pycache__" in path.as_posix():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        seeds |= {int(m) for m in re.findall(r"\bseed\s*=\s*(\d{1,6})\b", text)}
    assert seeds, "no example seed found in the package source - has the pattern changed?"
    bad = {}
    for seed in sorted(seeds):
        renderer = gpu_of(get_default_stealth_prefs(seed=seed, timezone="America/New_York", locale="en-US"))["renderer"]
        if _SOFTWARE.search(renderer):
            bad[seed] = renderer
    assert not bad, (
        f"seeds written into this package's own source draw a software "
        f"renderer: {bad}")
