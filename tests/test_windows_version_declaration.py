"""The Windows version a session declares to the engine: one draw per seed, handed over in two variables born from one value.

``windows_version_to_declare(seed)`` answers "what Windows version does this session declare" as ``10.0.<build>.<ubr>``, drawn
from the joint frequency of (build, UBR) among Firefox 162 installations on Windows 11 (``scripts/tables/sources/windows-version.json``,
from Mozilla crash-stats, written as the table ``windows_versions`` of the generator: the field ``windows_version``). ``launch.build_launch_env`` writes ``STEALTHFOX_WINDOWS_VERSION`` (that string) and
``MOZ_GFX_SPOOF_WINDOWS_VERSION`` (``10,0,<build>,<ubr>``, the form ``widget/windows/GfxInfo.cpp`` reads) from it, over whatever
the caller's environment says; with no version declared, neither is in the environment.
"""
from __future__ import annotations

import collections
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

from _exit_support import a_session_without_a_proxy
from invisible_core import environment, generate_profile, windows_version
from invisible_core._fpforge.generate import TABLES, pin_keys
from invisible_core._fpforge.pick import pick_option
from invisible_core._engine_env import GFX_SPOOF_WINDOWS_VERSION, without_the_hosts
from invisible_core.constants import FIREFOX_UPSTREAM_VERSION
from invisible_core.launch import build_launch_env
from invisible_core.windows_version import gfx_spoof_value, windows_version_to_declare

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "scripts" / "tables" / "sources" / "windows-version.json").read_text(encoding="utf-8"))
BUILDS = {26100, 26200, 26300}
_FORM = re.compile(r"^10\.0\.(\d+)\.(\d+)$")
_GFX_FORM = re.compile(r"^10,0,(\d+),(\d+)$")
#: Seeds of the frequency test. The draw is a pure function of the seed, so the counts below are fixed numbers, not a sample
#: that can change from one run to the next.
N_SEEDS = 200_000
#: The bound on |count - N*p| for a row (or a build) of probability p: SIGMAS standard deviations of the binomial,
#: sqrt(N*p*(1-p)), plus one for the counts being integers. With 83 rows and 3 builds, 5 sigma is a bound a correct uniform draw
#: keeps by a wide margin (the worst row of the pinned run is 2.5 sigma), and one that a wrong cumulative sum, a wrong weight or a
#: row skipped breaks (a row of 1% off by half its weight is 100 sigma).
SIGMAS = 5


def _bound(p):
    return SIGMAS * math.sqrt(N_SEEDS * p * (1 - p)) + 1


def _rows():
    return sorted((r["build"], r["ubr"], r["installs"]) for r in DATA["rows"])


# --- one seed, one value, on every process -----------------------------------------------------------------------

def test_the_same_seed_gives_the_same_string():
    assert windows_version_to_declare(42) == windows_version_to_declare(42)
    assert windows_version_to_declare(0) == windows_version_to_declare(0)


def test_the_same_seed_gives_the_same_bytes_in_a_fresh_process():
    seeds = [0, 1, 7, 42, 4242, 123456789, 2**31 - 1]
    code = ("import sys; from invisible_core.windows_version import windows_version_to_declare as w; "
            "print('\\n'.join(w(int(s)) for s in sys.argv[1:]))")
    out = subprocess.run([sys.executable, "-c", code] + [str(s) for s in seeds], check=True, capture_output=True,
                         env={"PYTHONPATH": str(ROOT / "src"), "PATH": "", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
                         timeout=60).stdout.decode("ascii")
    assert out.split() == [windows_version_to_declare(s) for s in seeds]


def test_the_value_is_pinned_for_a_few_seeds():
    """Pins the draw (the stream of the field, the weights of the table): a change to any of them moves every persona at once.
    The four expected values are fixings taken from the code (what it gives for these seeds), not from a source outside it."""
    assert {s: windows_version_to_declare(s) for s in (0, 3, 7, 42)} == {
        0: "10.0.26300.10248", 3: "10.0.26300.10248", 7: "10.0.26300.9974", 42: "10.0.26300.10248"}


def test_the_value_is_the_field_of_the_profile_and_no_pin_can_name_it():
    """One value: the profile of a seed holds it, with any pins, and no pin can set another."""
    for seed in (0, 7, 42):
        pinned = generate_profile(seed, pin={"screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0})
        assert generate_profile(seed).windows_version == pinned.windows_version == windows_version_to_declare(seed)
    assert "windows_version" not in pin_keys()
    with pytest.raises(ValueError, match="no pref reads this field"):
        generate_profile(7, pin={"windows_version": "10.0.26100.1"})


# --- the shape of the value -------------------------------------------------------------------------------------

def test_every_value_is_10_0_build_ubr_with_a_build_of_the_set_and_the_gfx_form_has_the_same_four_numbers():
    for seed in range(5000):
        value = windows_version_to_declare(seed)
        m = _FORM.match(value)
        assert m, value
        build, ubr = int(m.group(1)), int(m.group(2))
        assert build in BUILDS and ubr > 0
        g = _GFX_FORM.match(gfx_spoof_value(value))
        assert g and (int(g.group(1)), int(g.group(2))) == (build, ubr), (value, gfx_spoof_value(value))


@pytest.mark.parametrize("bad", ["", "10.0.26100", "10.0.26100.9711.1", "10.0.26100.x", "10,0,26100,9711", "10.0.-1.2", "10.0..2"])
def test_gfx_spoof_value_refuses_what_is_not_a_declared_version(bad):
    with pytest.raises(ValueError):
        gfx_spoof_value(bad)


# --- the frequencies ----------------------------------------------------------------------------------------------

def test_the_frequency_of_every_row_and_every_build_is_its_share_of_the_data():
    rows = _rows()
    total = sum(w for _, _, w in rows)
    # The generator's own pick of the field, over the options of its table, is the whole of the draw; the public function
    # builds a whole profile around it, which 200000 times is minutes. The two are the same over a thousand seeds.
    options = TABLES["windows_versions"].rows([])
    assert [pick_option(s, "windows_version", options) for s in range(1000)] == [windows_version_to_declare(s) for s in range(1000)]
    counts = collections.Counter(pick_option(s, "windows_version", options) for s in range(N_SEEDS))
    assert set(counts) <= {"10.0.%d.%d" % (b, u) for b, u, _ in rows}, "a value outside the rows of the data"
    off = []
    for b, u, w in rows:
        p = w / total
        got = counts["10.0.%d.%d" % (b, u)]
        if abs(got - N_SEEDS * p) > _bound(p):
            off.append((b, u, got, round(N_SEEDS * p, 1), round(_bound(p), 1)))
    assert not off, "(build, ubr, got, expected, bound) outside %d sigma: %s" % (SIGMAS, off)
    for build in sorted(BUILDS):
        p = sum(w for b, _, w in rows if b == build) / total
        got = sum(n for v, n in counts.items() if v.split(".")[2] == str(build))
        assert abs(got - N_SEEDS * p) <= _bound(p), (build, got, N_SEEDS * p, _bound(p))


# --- the data -----------------------------------------------------------------------------------------------------

def test_the_data_is_for_the_firefox_major_of_the_engine_of_the_seal():
    """A new engine major needs a new capture: the data names its Firefox version and the seal names the engine's."""
    assert DATA["_meta"]["firefox_version"] == int(FIREFOX_UPSTREAM_VERSION.split(".")[0])


def test_the_builds_are_exactly_26100_26200_26300_and_the_installs_are_positive_integers():
    assert {r["build"] for r in DATA["rows"]} == BUILDS
    assert set(DATA["_meta"]["builds"]) == BUILDS
    for r in DATA["rows"]:
        assert type(r["installs"]) is int and r["installs"] > 0, r
        assert type(r["ubr"]) is int and r["ubr"] > 0, r
    keys = [(r["build"], r["ubr"]) for r in DATA["rows"]]
    assert len(keys) == len(set(keys)), "a (build, ubr) twice"


def test_the_data_says_where_it_comes_from():
    source = DATA["_meta"]["source"]
    assert source["repository"] == "oss-invisible/DualStack"
    assert re.fullmatch(r"[0-9a-f]{64}", source["sha256"])
    assert source["path"].endswith("windows_version_frequencies.json") and source["script"].endswith("windows_version_frequencies.py")
    assert DATA["_meta"]["limit"], "the limit of the data is part of the data"


# --- the environment of the engine --------------------------------------------------------------------------------

def _pair(env):
    v = env[environment.WINDOWS_VERSION]
    return v, env[GFX_SPOOF_WINDOWS_VERSION]


def test_build_launch_env_writes_both_variables_from_one_value():
    for seed in (0, 7, 42):
        declared = windows_version_to_declare(seed)
        env = build_launch_env({}, base_env={}, windows_version_declared=declared, exit_has_no_ipv4=False)
        v, g = _pair(env)
        assert v == declared and g == gfx_spoof_value(declared)
        assert g.replace(",", ".") == v, "the same four numbers"


def test_a_value_of_the_callers_environment_never_wins():
    base = {environment.WINDOWS_VERSION: "10.0.19045.1", GFX_SPOOF_WINDOWS_VERSION: "10,0,19045,1", "PATH": "/usr/bin"}
    env = build_launch_env({}, base_env=base, windows_version_declared="10.0.26200.9711", exit_has_no_ipv4=False)
    assert _pair(env) == ("10.0.26200.9711", "10,0,26200,9711")
    assert env["PATH"] == "/usr/bin"
    only_one = build_launch_env({}, base_env={GFX_SPOOF_WINDOWS_VERSION: "10,0,1,1"}, windows_version_declared="10.0.26300.9818", exit_has_no_ipv4=False)
    assert _pair(only_one) == ("10.0.26300.9818", "10,0,26300,9818")
    only_other = build_launch_env({}, base_env={environment.WINDOWS_VERSION: "10.0.1.1"}, windows_version_declared="10.0.26300.9818", exit_has_no_ipv4=False)
    assert _pair(only_other) == ("10.0.26300.9818", "10,0,26300,9818")


def test_another_spelling_of_the_names_does_not_survive_next_to_the_declared_one():
    base = {"moz_gfx_spoof_windows_version": "10,0,1,1", "Stealthfox_Windows_Version": "10.0.1.1"}
    env = build_launch_env({}, base_env=base, windows_version_declared="10.0.26200.9711", exit_has_no_ipv4=False)
    assert sorted(k for k in env if k.upper() in (environment.WINDOWS_VERSION, GFX_SPOOF_WINDOWS_VERSION)) == sorted(
        (environment.WINDOWS_VERSION, GFX_SPOOF_WINDOWS_VERSION))


def test_with_no_version_declared_neither_variable_is_there_even_if_the_base_had_them():
    base = {environment.WINDOWS_VERSION: "10.0.19045.1", GFX_SPOOF_WINDOWS_VERSION: "10,0,19045,1", "PATH": "/usr/bin"}
    env = build_launch_env({}, base_env=base, exit_has_no_ipv4=False)
    assert environment.WINDOWS_VERSION not in env and GFX_SPOOF_WINDOWS_VERSION not in env
    assert env["PATH"] == "/usr/bin"
    env = build_launch_env({}, base_env=base, windows_version_declared=None, exit_has_no_ipv4=False)
    assert environment.WINDOWS_VERSION not in env and GFX_SPOOF_WINDOWS_VERSION not in env


def test_a_value_of_this_process_does_not_reach_the_engine_either(monkeypatch):
    monkeypatch.setenv(environment.WINDOWS_VERSION, "10.0.19045.1")
    monkeypatch.setenv(GFX_SPOOF_WINDOWS_VERSION, "10,0,19045,1")
    env = build_launch_env({}, exit_has_no_ipv4=False)
    assert environment.WINDOWS_VERSION not in env and GFX_SPOOF_WINDOWS_VERSION not in env


def test_the_moz_variable_passes_the_filter_only_because_the_registry_lists_it(monkeypatch):
    host = {GFX_SPOOF_WINDOWS_VERSION: "10,0,26200,9711", "MOZ_DISABLE_SOCKET_PROCESS": "1"}
    assert GFX_SPOOF_WINDOWS_VERSION in environment.MOZ_SET_BY_THE_CORE
    kept = without_the_hosts(dict(host))
    assert GFX_SPOOF_WINDOWS_VERSION in kept and "MOZ_DISABLE_SOCKET_PROCESS" not in kept
    monkeypatch.setattr(environment, "FAMILIES_PASSED",
                        tuple(n for n in environment.FAMILIES_PASSED if n != GFX_SPOOF_WINDOWS_VERSION))
    assert GFX_SPOOF_WINDOWS_VERSION not in without_the_hosts(dict(host))


def test_the_name_is_in_the_registry_as_a_handoff():
    assert environment.WINDOWS_VERSION == "STEALTHFOX_WINDOWS_VERSION"
    assert environment.WINDOWS_VERSION in environment.HANDOFFS and environment.WINDOWS_VERSION in environment.READ


def test_the_package_exports_the_function():
    import invisible_core
    assert invisible_core.windows_version_to_declare is windows_version.windows_version_to_declare
    assert "windows_version_to_declare" in invisible_core.__all__


# --- every road that composes the engine's environment ---------------------------------------------------------------
#
# The roads: `launch.build_launch_env` (the core's own launch plan, and the wrapper's `build_env`), `_engine_env.compose`, which
# `juggler.connection.launch` calls to BORN the environment of every process it starts (`juggler.instance.launch` goes through it),
# and the security-state generation, which starts the engine from `_engine_env.compose` too. Each writes both variables from the
# one declared value when it knows it, and none of them lets a value of the caller or of the host through when it does not.

HOST = {environment.WINDOWS_VERSION: "10.0.19045.1", GFX_SPOOF_WINDOWS_VERSION: "10,0,19045,1"}
DECLARED = "10.0.26200.9711"


def _ours(env):
    return {k: v for k, v in env.items() if k.upper() in HOST}


def test_compose_writes_both_from_the_declared_value_over_the_callers():
    from invisible_core._engine_env import compose
    got = compose(dict(HOST, PATH="/usr/bin"), None, DECLARED)
    assert _ours(got) == {environment.WINDOWS_VERSION: DECLARED, GFX_SPOOF_WINDOWS_VERSION: "10,0,26200,9711"}
    assert got["PATH"] == "/usr/bin"


def test_compose_with_no_version_takes_both_out_whatever_their_spelling():
    from invisible_core._engine_env import compose
    raw = dict(HOST, **{"moz_gfx_spoof_windows_version": "10,0,1,1", "Stealthfox_Windows_Version": "10.0.1.1", "PATH": "/usr/bin"})
    got = compose(raw)
    assert _ours(got) == {} and got["PATH"] == "/usr/bin"


def test_composing_twice_keeps_the_version_only_when_the_second_is_given_it():
    """`build_launch_env` composes, and `connection.launch` composes the result again: the second takes the first's variables
    away unless it is handed the same version."""
    from invisible_core._engine_env import compose
    first = build_launch_env({}, base_env={}, windows_version_declared=DECLARED, exit_has_no_ipv4=False)
    assert _ours(compose(first, None, DECLARED)) == _ours(first)
    assert _ours(compose(first)) == {}


class _Stop(Exception):
    pass


@pytest.fixture
def spawned(monkeypatch):
    """The environment `juggler.connection.launch` would have started the engine with."""
    from invisible_core.juggler import connection
    seen = {}

    def spawn(executable, argv, env):
        seen["env"] = dict(env)
        raise _Stop()

    monkeypatch.setattr(connection, "_spawn_posix", spawn)
    monkeypatch.setattr(connection, "_spawn_windows", spawn)

    def run(**kwargs):
        with pytest.raises(_Stop):
            connection.launch("/bin/firefox", "/tmp/profile", proxy_command=a_session_without_a_proxy(), **kwargs)
        return seen["env"]

    return run


def test_connection_launch_writes_both_from_the_declared_value_over_the_named_environment_and_the_process_s(spawned, monkeypatch):
    got = spawned(env=dict(HOST, PATH="/usr/bin"), windows_version=DECLARED)
    assert _ours(got) == {environment.WINDOWS_VERSION: DECLARED, GFX_SPOOF_WINDOWS_VERSION: "10,0,26200,9711"}
    for name, value in HOST.items():
        monkeypatch.setenv(name, value)
    got = spawned(windows_version=DECLARED)                     # env=None: this process's
    assert _ours(got) == {environment.WINDOWS_VERSION: DECLARED, GFX_SPOOF_WINDOWS_VERSION: "10,0,26200,9711"}


def test_connection_launch_with_no_version_lets_no_value_of_the_caller_or_the_host_through(spawned, monkeypatch):
    assert _ours(spawned(env=dict(HOST, PATH="/usr/bin"))) == {}
    for name, value in HOST.items():
        monkeypatch.setenv(name, value)
    assert _ours(spawned()) == {}, "env=None is os.environ, and its value is the host's"


def test_instance_launch_declares_the_version_of_its_seed_and_none_without_one(monkeypatch, tmp_path):
    from invisible_core.juggler import connection, instance
    seen = {}

    def launch(executable, profile, **kwargs):
        seen.update(kwargs)
        raise _Stop()

    monkeypatch.setattr(connection, "launch", launch)
    monkeypatch.setattr(instance, "write_user_js", lambda *a, **k: None)
    for seed, expected in ((0, "10.0.26300.10248"), (7, "10.0.26300.9974"), (None, None)):
        with pytest.raises(_Stop):
            instance.launch("/bin/firefox", profile_dir=str(tmp_path), env=dict(HOST), seed=seed, exit=None)
        assert seen["windows_version"] == (None if seed is None else windows_version_to_declare(seed)) == expected


def test_the_security_state_generation_starts_the_engine_with_no_version(monkeypatch, tmp_path):
    from invisible_core import _security_state_generate as gen
    seen = {}

    def popen(argv, **kwargs):
        seen["env"] = dict(kwargs["env"])
        raise OSError("not started: the environment is what is looked at")

    for name, value in HOST.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(gen.subprocess, "Popen", popen)
    profile = tmp_path / "profile"
    profile.mkdir()
    with pytest.raises(gen.GenerationError):
        gen._run(["/bin/firefox"], tmp_path, profile, 1.0)
    assert _ours(seen["env"]) == {}, "a generation shows no page and declares no version, and the host's never reaches it"
