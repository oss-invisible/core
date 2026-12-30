"""Refuse to run the suite against a DIFFERENT copy of the package than the one
being edited.

This exists because the failure it catches is invisible and it has already cost
real work. On 2026-07-27, mid-release, `pytest` in this repo was reading
`site-packages` rather than `src/`, and it produced two separate wrong verdicts
in the same hour:

  * three tests went red claiming fixes that were sitting on disk were absent -
    they were reading the published wheel, which predated them;
  * five mutation checks all reported SURVIVED, i.e. "this gate is not a gate",
    because mutating the checkout's files could not affect what the suite read.
    The gate was fine. The measurement was not.

How it happens without anyone doing anything wrong: bumping `CORE_REVISION`
makes the consumers' `invisible-core==` pin mismatch, `enforce_core_pin` runs at
the first line of a consumer's `__init__`, its autofix defaults to ON, and it
performs a real `pip install --force-reinstall` of the PUBLISHED core over the
editable install. Any process that imports a consumer does it - a test run in
another repo, another editor window, a background job. Reinstalling editable does
not help for long, because the next consumer import repairs it straight back.

The check is cheap and it fails with the remedy. It only applies in a git
checkout: an unpacked sdist ships `src/` and `tests/` too, and there the
installed copy is legitimately the one under test.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import ssl
import subprocess
import threading
import types

import pytest

# A test that names the platform ``win32`` on another system makes ``ssl`` take the Windows path of ``load_default_certs``, which asks for
# ``ssl.enum_certificates``: only Python on Windows has it. A Windows with an empty store is what such a test can stand for.
if not hasattr(ssl, "enum_certificates"):
    ssl.enum_certificates = lambda store_name: []

# A test reaches the network, the engine or a display only when it is marked
# e2e, and a default test that tries is refused before the call happens
# (`invisible_core.testing.world`, [B345]). The stack watchdog is loaded here too
# and not in addopts, which every repository of the family writes the same. The
# install job, whose runner has no invisible_core on purpose, blocks both with
# -p no:<name>.
pytest_plugins = ["invisible_core.testing.world", "invisible_core.testing.stack_watchdog"]

_REPO = pathlib.Path(__file__).resolve().parents[1]

# A tracking key is a secret and the log of a run is public: the report of every test is rewritten by
# `invisible_core.testing.hidden_keys`, as the hook of this conftest.
# ⛔ LOADED FROM ITS FILE. Under its dotted name the import runs `invisible_core/__init__.py` first, with every dependency of the core, and
# the install job (user-install.yml) has none of them on purpose: it stopped on `No module named 'platformdirs'` before a single test.
_spec = importlib.util.spec_from_file_location("hidden_keys_from_its_file", _REPO / "src" / "invisible_core" / "testing" / "hidden_keys.py")
_hidden_keys = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_hidden_keys)
pytest_no_key_in_a_report = _hidden_keys.pytest_no_key_in_a_report

# ⛔ A SUBPROCESS ESCAPES EVERYTHING THIS FILE GUARDS, so this is where it is
# caught. `pythonpath = ["src"]` in the pyproject points pytest ITSELF at this
# tree; a child `python -c "import invisible_core"` spawned by a test gets none
# of that and falls back to the interpreter's editable install - which on a
# machine with several checkouts is somebody else's tree on somebody else's
# commit. Measured 2026-09-16 from a git worktree: `test_seal_version.py`
# compared `__version__` in-process (30.23.0, this tree) against the same
# attribute read by its own child process (30.22.0, the shared checkout), and
# went red on a comparison between two correct answers to two different
# questions. The same hole had been closed one test file at a time
# (`test_english.py`); it is closed once here, at import, before any test
# spawns anything.
_SRC = str(_REPO / "src")
if _SRC not in os.environ.get("PYTHONPATH", "").split(os.pathsep):
    os.environ["PYTHONPATH"] = _SRC + (
        os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")


def pytest_configure(config):
    # Which part of the default selection this runner runs (tests/_shards.py): read once and taken out of the environment, so that a pytest
    # a test starts runs all of what it is given. The workers of xdist have it from the controller.
    worker = getattr(config, "workerinput", None)
    config._shard = worker.get("shard") if worker is not None else os.environ.pop("CORE_TEST_SHARD", None)

    if not (_REPO / ".git").exists():
        return                       # not a dev checkout; nothing to compare against

    try:
        import invisible_core
    except Exception:
        # NOT importable is not this guard's business. It broke `user-install.yml`
        # on 2026-07-27 with `INTERNALERROR> ModuleNotFoundError`: that workflow
        # collects from the checkout before the package is on the path, so an
        # unconditional import here turned a guard into the thing that fails the
        # run. A gate that breaks a run it was not asked about is worse than the
        # bug it watches for.
        return

    installed = pathlib.Path(invisible_core.__file__).resolve()
    expected = (_REPO / "src" / "invisible_core").resolve()
    if expected in installed.parents:
        return

    raise pytest.UsageError(
        "\n"
        "  This suite is about to test a DIFFERENT copy of invisible_core than\n"
        "  the one in this checkout, so every result would be about the wrong\n"
        f"  files.\n\n"
        f"    importing : {installed}\n"
        f"    editing   : {expected}\n\n"
        "  Almost always this is the pin autofix: a consumer's import saw a\n"
        "  version mismatch and force-reinstalled the PUBLISHED core over the\n"
        "  editable install. Fix and keep it fixed with:\n\n"
        "    python -m pip install -e . --no-deps\n"
        "    export INVISIBLE_CORE_AUTOFIX=off\n\n"
        "  The second line matters: without it the next consumer import undoes\n"
        "  the first.")


@pytest.hookimpl(optionalhook=True)     # a hook of xdist, which a run may have turned off
def pytest_configure_node(node):
    node.workerinput["shard"] = node.config._shard


def pytest_report_header(config):
    if config._shard:
        return "part %s of the selection: the other runners run the rest (tests/_shards.py)" % config._shard


def pytest_collection_modifyitems(config, items):
    if not config._shard:
        return
    import _shards

    mine = _shards.mine([item.nodeid for item in items], *_shards.parse(config._shard))
    left = [item for item, kept in zip(items, mine) if not kept]
    items[:] = [item for item, kept in zip(items, mine) if kept]
    config.hook.pytest_deselected(items=left)


@pytest.fixture
def later(monkeypatch):
    """`later(delay, act, *args)` starts its timer when a call of the test's thread says it is about to wait, not before: the call
    has written its command and taken its mark by then, so what the timer delivers comes after them however long the thread is
    held."""
    from invisible_core.juggler import waiting

    pending = []

    def said(_for_reply):
        while pending:
            pending.pop(0).start()
    monkeypatch.setattr(waiting, "about_to_wait", said)
    return lambda delay, act, *args: pending.append(threading.Timer(delay, act, args))


@pytest.fixture(autouse=True)
def _the_environment_is_given_back():
    """A test that writes `os.environ` directly leaves the variable for every test after it.

    `monkeypatch` gives back what it set, but a library call that assigns the variable itself does not (`pin` marks a repair attempt this
    way, to be inherited by the process it starts), and neither does a test that writes it by hand. The variable then reads as set in
    whichever test runs next, in a file that has nothing to do with the first: an order-dependent result that passes alone.

    Fixed here, once, for the whole suite and not in the tests that leak: what is left of `os.environ` at the end of a test is what it
    was before the test, whoever changed it. It puts back only the names that differ, so a variable `monkeypatch` has already
    restored is not written twice."""
    before = dict(os.environ)
    yield
    for name in [n for n in os.environ if n not in before]:
        del os.environ[name]
    for name, value in before.items():
        if os.environ.get(name) != value:
            os.environ[name] = value


@pytest.fixture(scope="session")
def _empty_git_config(tmp_path_factory):
    """An empty file for git to read as the user's global configuration."""
    path = tmp_path_factory.mktemp("git-config") / "gitconfig"
    path.write_text("", encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _git_in_a_test_is_nobodys_git(monkeypatch, request, _empty_git_config):
    """A test that builds a toy repository with `git init` and `git commit` works in THAT repository and reads nobody's configuration.

    The variables that tie a process to a repository (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_OBJECT_DIRECTORY` and the rest of
    `invisible_core.hooks.HOOK_LOCATION_VARIABLES`) override `-C` and the current directory, so with one of them inherited every git
    call of every toy repository addresses the repository named by the variable instead. git exports them to a hook (pre-push sets
    `GIT_DIR`), and a person can set one by hand; either way the toy `init` and `commit` landed in the real clone and set `core.bare`
    there. Only the hook cleared them, for the gates it launches; the tests did not, so a suite started any other way was not safe.

    The variables that change how Git for Windows translates a path (`MSYS_NO_PATHCONV` and the rest of
    `invisible_core.hooks.GIT_PATH_TRANSLATION_VARIABLES`) are deleted too: inherited from a Git Bash that exports them, they make
    `git-upload-pack` read a `file:///C:/...` URL as `/C:/...`, and every toy clone over a file URL fails.

    The variables through which a pusher configures the hook (`INVISIBLE_NAME_CHECK`, `INVISIBLE_PIN_CHECK`, the declared skips
    and the rest of `invisible_core.hooks.HOOK_POLICY_VARIABLES`) are deleted too: a test that runs the policy on its own toy
    repository sets the ones it is about, and the pusher's values (a scanner path, a `=skip`) are not the test's.

    The lists are the hook's own: one definition of what ties a process to a repository, so a name added there is cleared here too.
    The user's global configuration and the system's are not read either (an empty file stands in for the first, `GIT_CONFIG_NOSYSTEM`
    for the second): a toy repository's behaviour (the default branch, line endings, signing, the identity) is what the test sets, not
    what the machine running it has. A test that needs one of these names sets it itself, after this has run. A test marked `e2e` is
    left alone, as in the fixtures above: it runs in a job of its own, and the install job has no `invisible_core` to take the list from."""
    if request.node.get_closest_marker("e2e"):
        return
    from invisible_core.hooks import GIT_PATH_TRANSLATION_VARIABLES, HOOK_LOCATION_VARIABLES, HOOK_POLICY_VARIABLES

    for name in (*HOOK_LOCATION_VARIABLES, *GIT_PATH_TRANSLATION_VARIABLES, *HOOK_POLICY_VARIABLES):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(_empty_git_config))


#: The directory of the run's tracking key, one per process, made at its first use.
_KEY_FOLDER: list = []


def _the_folder_of_the_key(tmp_path_factory) -> str:
    if not _KEY_FOLDER:
        from invisible_core.testing.tracking import write_lab_key

        _KEY_FOLDER.append(write_lab_key(str(tmp_path_factory.mktemp("tracking"))))
    return _KEY_FOLDER[0]


@pytest.fixture(scope="session")
def _the_key_of_the_tests(tmp_path_factory):
    """A launch starts only with a tracking key: the run has one of its own, never the person's. An `e2e` module that starts a
    browser asks for it with `usefixtures`; every other test has it from the hook below. Not autouse: the install job runs its
    e2e tests with pytest alone, where the package cannot be imported."""
    from invisible_core import environment

    folder = _the_folder_of_the_key(tmp_path_factory)
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv(environment.TRACKING_DIR, folder)
        yield folder


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_protocol(item, nextitem):
    """The directory of the run's key is named in the environment of every test that is not `e2e`, from the setup of its
    fixtures, whatever their scope, to their teardown, so a browser a fixture starts and a process a test starts have it.

    Inside `invisible_core.testing.world` (`trylast`), which takes the library's variables out of the environment around such
    a test and gives back only what was there before it: a name that a fixture of a wider scope sets is gone after the first
    test."""
    if item.get_closest_marker("e2e"):
        yield
        return
    from invisible_core import environment

    with pytest.MonkeyPatch.context() as patched:
        patched.setenv(environment.TRACKING_DIR, _the_folder_of_the_key(item.config._tmp_path_factory))
        yield


@pytest.fixture(autouse=True)
def _a_launch_that_hands_its_own_environment_has_the_key(monkeypatch, request):
    """A unit test that hands a launch an environment without the variable is given the same directory, not the person's."""
    if request.node.get_closest_marker("e2e"):
        return
    from invisible_core import environment, tracking

    folder = request.getfixturevalue("_the_key_of_the_tests")
    named = tracking.directory
    monkeypatch.setattr(tracking, "directory", lambda env: named(env) if env.get(environment.TRACKING_DIR) else folder)


@pytest.fixture(autouse=True)
def _no_geoip_download(monkeypatch, request):
    """Stop the GeoIP database download from escaping a test that thinks it is
    hermetic.

    The "auto" language lookup (`_geo._egress_country`, the public
    `resolve_session_locale` until 36.x) ends in
    `ip_to_country(ip, ensure_geoip_mmdb())`,
    and the ARGUMENT is evaluated before the call. A test that monkeypatches
    `ip_to_country` has therefore protected nothing: `ensure_geoip_mmdb()` still
    runs first, still reaches the network, and when it fails the exception
    lands in the `except` clause that falls back to en-US.

    Measured 2026-08-12, CI run 31644820165 on the core: one job out of eight -
    windows-latest / 3.13, while windows 3.12 and 3.14 and every ubuntu passed -
    went red on `test_a_resolved_locale_stays_quiet` with
    `assert 'en-US' == 'it-IT'` and a `RemoteDisconnected` in the captured
    stderr. The test names its expectation correctly and had monkeypatched the
    resolver; the download underneath it had not been considered. Re-running
    the same commit was green, which is the shape that makes this expensive: it
    reads as a flake, so it gets re-run rather than fixed, and a red job on a
    push people are about to trust is exactly when nobody wants to investigate.

    THREE tests reach `resolve_session_locale` and none neutralised the
    download. One of the three is worse than red - it patches `ip_to_country` to
    raise and asserts on the warning text, and the network failure produces a
    warning that satisfies the same assertion, so it passes for the wrong
    reason either way.

    Fixed HERE and not in the three call sites, per rule 16: after the fix the
    places that know "the suite does not download the GeoIP database" must be
    one, not three, or the fourth test written next month reopens it.

    The opt-out is the EXISTING `e2e` marker, not a new one. `e2e` is declared
    as "needs something outside this process - the network, the real patched
    binary, or a display", which is this exact case, and it is already excluded
    from the default selection. A new marker was the first idea and it is
    wrong twice over: `--strict-markers` would refuse it until declared, and
    the marker block is byte-identical across every repository that pins this
    package (three when this was written, two since invisible_firefox was
    deleted 2026-08-18) with `test_marker_vocabulary.py` failing when they
    drift - so one convenience here would have to be copied into the other
    package, which has no use for it.

    It STUBS rather than refuses, and that is the second decision. Raising
    makes the defect loud but hands every future test a rule to remember, which
    is the same shape as the bug. Returning a path that no hermetic test ever
    opens - the three that reach here have all monkeypatched `ip_to_country`, so
    the value is passed and dropped - makes the suite hermetic by construction
    and needs nobody to know. A test that really wants the database is `e2e` by
    the vocabulary's own definition and gets the real function back.
    """
    if request.node.get_closest_marker("e2e"):
        return
    import invisible_core._geo as _dl

    sentinella = pathlib.Path(__file__).with_name("_geoip_db_not_downloaded_in_tests.mmdb")
    monkeypatch.setattr(_dl, "ensure_geoip_mmdb", lambda *a, **kw: sentinella,
                        raising=False)


@pytest.fixture(autouse=True)
def _no_security_state_download(monkeypatch, request):
    """The launch places the security state in its profile (`launch.write_user_js`), and a launch is made by many tests that think they are hermetic.

    A cold cache would download Mozilla's collections in line and run the engine's generate mode, so the function the launch calls is stubbed, as `ensure_geoip_mmdb`
    is above: nothing ready, no request, no engine. The tests of the security state itself bring the real one back by name, and a test marked `e2e` (it needs the
    network or the engine, by that marker's own definition) gets it untouched."""
    if request.node.get_closest_marker("e2e"):
        return
    import invisible_core._security_state as _ss

    monkeypatch.setattr(_ss, "ensure_security_state", lambda *a, **kw: None)


class _ExitNotAskedInTests(ConnectionError):
    """What a hermetic test gets when it asks the network for its exit."""


@pytest.fixture(autouse=True)
def _no_egress_discovery(monkeypatch, request):
    """The sibling of the fixture above, for the other half of the round trip.

    Since 49.46.0 `prepare_session_geo` asks for the exit address with a proxy
    or without one (28-valori-dell-host.md A16), and `get_default_stealth_prefs`
    goes through it by default. A hermetic test that reaches either would make
    a real request from the machine running the suite, and its answer - the
    zone and the language of wherever CI happens to run - would decide what the
    test sees.

    It FAILS the request instead of inventing an address, which is the one
    difference from the fixture above: a stubbed path there is dropped unread,
    while an address here would BE the answer, and an answer no test chose is
    the defect itself. The callers already treat a failed discovery as their
    real code does: an explicit zone goes on without a position, "auto" raises.

    The refusal sits on `_geo`'s OWN seam to the network (`_geo._http_get`),
    not on `measure_exit`: the tests of the measurement itself stub
    `_geo._http_get` and must still reach the real function, and every
    other module's `requests` - the downloads, which `responses` mocks one
    layer lower - is left alone. A test that wants an exit stubs
    `_geo.measure_exit` or `_geo._http_get`, which overrides this;
    an `e2e` test gets the network.

    A measurement reads the certificate authorities it trusts before its first
    request (`_geo._SharedTrust`, about 140 ms). While the request is refused
    nothing is verified, so nothing is read: every seed of a sweep would pay it
    for requests that are never made. A test that lets requests through (its own
    `_geo._http_get`, `_tunnel_lab.laboratory`) gets the real trust.

    The core keeps no exit between two calls; a request still in flight
    (`_geo._egress_flight`) is cleared, so each test starts with nothing in
    flight: an answer one test chose must not be the answer of the next.

    The name of a SOCKS proxy is the other thing a measurement asks the
    network (`_geo._proxy_addresses`, one lookup per measurement): a test that
    gives a name such as `gw.example` would look it up. The stand-in answers
    the name itself as the only address, which is what the real function
    answers when the lookup fails, so the fakes see the proxy URLs of a name;
    a test that wants the lookup puts the real one back
    (`_tunnel_lab.laboratory`).
    """
    if request.node.get_closest_marker("e2e"):
        return
    from invisible_core import _geo, _trust

    def refuse(*a, **kw):
        raise _ExitNotAskedInTests(
            "a hermetic test asked the network for its exit address; "
            "monkeypatch invisible_core._geo.measure_exit to give it one")

    def the_trust_of_a_measure():
        return None if _geo._http_get is refuse else _trust.Trust.of_requests()

    monkeypatch.setattr(_geo, "_http_get", refuse)
    monkeypatch.setattr(_geo, "_SharedTrust", types.SimpleNamespace(of_requests=the_trust_of_a_measure))
    monkeypatch.setattr(_geo, "_proxy_addresses", lambda endpoint: (endpoint.host,), raising=False)
    monkeypatch.setattr(_geo, "_egress_flight", None)


@pytest.fixture(autouse=True)
def _udp_exit_is_measured_only_through_loopback(monkeypatch, request):
    """The sibling of the two above, for the UDP half of the exit.

    `prepare_session_geo` measures a SOCKS5 proxy's UDP exit beside the TCP one (`invisible_core._udp_exit`), and a
    hermetic test that gives it `socks5://gw.example:1080` would look the name up on the network, or wait for a
    connection to a documentation address that never answers. So a hermetic test measures only through a gateway ON
    LOOPBACK (the fakes of `_udp_gateway.py`); any other proxy yields an `error` outcome, i.e. `unmeasured`, without
    a socket. An `e2e` test gets the network."""
    if request.node.get_closest_marker("e2e"):
        return
    import ipaddress

    from invisible_core import _udp_exit

    real = _udp_exit.probe_udp_exit

    def probe(endpoint, *args, **kwargs):
        try:
            loopback = ipaddress.ip_address(endpoint.host).is_loopback
        except ValueError:
            loopback = False
        return real(endpoint, *args, **kwargs) if loopback else _udp_exit.UdpProbe("error")

    monkeypatch.setattr(_udp_exit, "probe_udp_exit", probe)


@pytest.fixture(autouse=True)
def _geoip_check_memory_is_per_test(monkeypatch):
    """`ensure_geoip_mmdb` asks GitHub at most once per process: a test is a process of its own as far as that memory goes.

    The memory lives in the module, so there is one to clear only once the module is loaded. It is read from
    `sys.modules` and never imported here: the user-install job runs with pytest alone on the runner (the package under
    test is in a venv the test builds from the index), and an import in an autouse fixture fails the setup of every
    test of that job."""
    import sys

    geoip_db = sys.modules.get("invisible_core._geoip_db")
    if geoip_db is not None:
        monkeypatch.setattr(geoip_db, "_CHECKED_THIS_PROCESS", False, raising=False)


@pytest.fixture
def disk_of_before(monkeypatch):
    """The disk sizes of before in the generator, for the tests that find the digests of a time when the seeds drew them
    (`test_every_value_of_a_seed_of_*.py`)."""
    import _every_value_of_a_seed as judge
    from invisible_core._fpforge import generate as generator
    monkeypatch.setattr(generator, "TABLES", judge.tables_with_the_disk_of_before())


@pytest.fixture
def windows_versions_of_159(monkeypatch):
    """The Windows versions of before in the generator, for the tests that find the digests of a time when the data was
    captured on Firefox 159 (`test_every_value_of_a_seed_of_*.py`)."""
    import _every_value_of_a_seed as judge
    from invisible_core._fpforge import generate as generator
    monkeypatch.setattr(generator, "TABLES", judge.tables_with_the_windows_versions_of_159(generator.TABLES))


@pytest.fixture
def before_the_report_period(monkeypatch):
    """The judge without the report period of the mouse in the prefs, nor the prefs added after it, for the tests that find
    the digests of before the core declared them (`test_every_value_of_a_seed_of_*.py`)."""
    import _every_value_of_a_seed as judge
    real = judge._prefs
    monkeypatch.setattr(judge, "_prefs", lambda profile, platform: judge.as_before_the_prefs_added_last(real(profile, platform)))


@pytest.fixture
def stream_wait_of_before(monkeypatch):
    """The judge with the two ends of the opening of the silent output as they were before F554, for the tests that find the
    digests of before (`test_every_value_of_a_seed_of_*.py`)."""
    import _every_value_of_a_seed as judge
    real_prefs, real_values = judge._prefs, judge.values

    def values(seed, pins="no pin"):
        out = real_values(seed, pins)
        fields = out if pins == "no pin" else dict(out["profile"])
        for name, value in judge.STREAM_WAIT_OF_BEFORE.items():
            if name not in fields:
                raise KeyError(name)
            fields[name] = value
        return out if pins == "no pin" else dict(out, profile=fields)

    monkeypatch.setattr(judge, "_prefs", lambda profile, platform: judge.with_the_stream_wait_of_before(real_prefs(profile, platform)))
    monkeypatch.setattr(judge, "values", values)


@pytest.fixture
def closed_to_this_user():
    """`closed_to_this_user(path)` leaves the directory `path` as an administrator terminal left one (F511): on Windows no permission for this user
    (SYSTEM alone), on POSIX mode 000. An elevated runner may hold SeBackupPrivilege and SeRestorePrivilege, which walk past any DACL: off while the
    test runs. Asked of the system, not of the core, so the case is red on a core that has no answer to it."""
    shut, privileges = [], []
    if os.name == "nt":
        import ctypes
        adjust, was = ctypes.windll.ntdll.RtlAdjustPrivilege, ctypes.c_ubyte()
        for number in (17, 18):    # SeBackupPrivilege, SeRestorePrivilege
            if adjust(number, False, False, ctypes.byref(was)) == 0 and was.value:
                privileges.append(number)

    def close(path):
        shut.append(path)
        if os.name == "nt":
            subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F"], check=True, capture_output=True)
        else:
            os.chmod(path, 0)
        with pytest.raises(PermissionError):    # still open to this process: what follows would prove nothing
            os.scandir(path)

    yield close
    for path in shut:
        if os.name == "nt":
            subprocess.run(["icacls", str(path), "/reset", "/T", "/C"], check=False, capture_output=True)
        else:
            os.chmod(path, 0o700)
    for number in privileges:
        adjust(number, True, False, ctypes.byref(was))
