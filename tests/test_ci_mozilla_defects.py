"""scripts/ci_mozilla_defects.py is the shared matcher of known Mozilla defects, and ci/mozilla-defects.json is the core's list (empty today).

The rule it holds: a crash is excused only when it matches EXACTLY an entry (process, phase, thread or frames, optional reason) that holds
for the Firefox version of the engine under test; a match excuses the crash and nothing else. What is held here, every negative with a
positive beside it:

  1. match: by thread, by a frames prefix, with a reason; each declared field that differs is a miss (process, phase, thread, one frame,
     the order of the frames, the reason), a crash with fewer frames than the row is a miss, and there is no case folding, no pattern.
  2. range: a row whose range does not contain the engine is red at `check` and cannot match; the edges (`from` included, `major.*`,
     minor versions, a patch version of the engine).
  3. schema: a duplicate id, a signature with no process or no phase, with neither thread nor frames, unknown fields, a bad bug.
  4. exit codes: 0 / 1 / 2 (cannot run) / 3 (usage) on the command line.
  5. verdict: a matched crash with every measurement present is not red; a matched crash with a measurement missing is RED; one crash
     with no match is RED.
  6. the real ci/mozilla-defects.json passes `check` for the engine of this core's seal, and ci.yml runs that check (and reads the
     checker from main).
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_mozilla_defects.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
REAL_FILE = ROOT / "ci" / "mozilla-defects.json"
SEAL = ROOT / "src" / "invisible_core" / "seal.json"


def _load():
    spec = importlib.util.spec_from_file_location("ci_mozilla_defects_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


md = _load()

V = "159.0"


def row(**over):
    """A row shaped like the one a background-task shutdown crash would have (invented names)."""
    base = {
        "id": "D31",
        "bug": "",
        "firefox": {"from": "159.0", "to": "159.*"},
        "signature": {"process": "backgroundtask", "phase": "exit", "thread": "FSBroker",
                      "frames": ["mozilla::fake::Broker::Shutdown", "mozilla::fake::Broker::Join"]},
        "seen": "oss-invisible/wrapper/actions/runs/123456789/job/987654321",
        "why": "the broker thread is joined after its owner is gone, in the stock browser too",
    }
    base.update(over)
    return base


def sig(**over):
    s = copy.deepcopy(row()["signature"])
    s.update(over)
    return {k: v for k, v in s.items() if v is not None}


def crash(**over):
    base = {"process": "backgroundtask", "phase": "exit", "thread": "FSBroker",
            "frames": ["mozilla::fake::Broker::Shutdown", "mozilla::fake::Broker::Join", "mozilla::fake::Owner::Gone", "main"],
            "reason": "MOZ_CRASH(fake broker joined twice)"}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


def _file(tmp_path, data, name="defects.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return str(path)


def run(tmp_path, capsys, mode, rows, version=V, crash_record=None, extra=()):
    argv = [mode, "--file", rows if isinstance(rows, str) else _file(tmp_path, rows), "--engine-version", version]
    if crash_record is not None:
        argv += ["--crash", crash_record if isinstance(crash_record, str) else _file(tmp_path, crash_record, "crash.json")]
    argv += list(extra)
    code = md.main(argv)
    return code, capsys.readouterr().out


# --------------------------------------------------------------------------------------------- 1. match


@pytest.mark.parametrize("signature", [
    sig(frames=None, reason=None),                                   # by thread
    sig(thread=None, reason=None),                                   # by frames (a prefix of the crash's frames)
    sig(thread=None, frames=["mozilla::fake::Broker::Shutdown"], reason=None),  # a shorter prefix
    sig(reason="MOZ_CRASH(fake broker joined twice)"),               # with the reason
], ids=["thread", "frames", "frames-prefix", "reason"])
def test_an_exact_match_names_the_defect(signature):
    r = row(signature=signature)
    assert md.match([r], V, crash()) is r


@pytest.mark.parametrize("field,value", [
    ("process", "gpu"),
    ("phase", "run"),
    ("thread", "OtherThread"),
    ("thread", "fsbroker"),                    # no case folding
    ("thread", "FSBroker "),                   # no trimming
    ("reason", "MOZ_CRASH(another reason)"),
    ("reason", None),                          # the crash has no reason at all
], ids=["process", "phase", "thread", "thread-case", "thread-space", "reason", "reason-absent"])
def test_a_declared_field_that_differs_is_a_miss(field, value):
    full = row(signature=sig(reason="MOZ_CRASH(fake broker joined twice)"))
    assert md.match([full], V, crash()) is full  # the positive beside it
    assert md.match([full], V, crash(**{field: value}) if value is not None else {k: v for k, v in crash().items() if k != field}) is None


def test_a_different_frame_or_a_different_order_is_a_miss():
    r = row(signature=sig(thread=None))
    assert md.match([r], V, crash()) is r
    other = crash()
    other["frames"][1] = "mozilla::fake::Broker::Other"
    assert md.match([r], V, other) is None
    swapped = crash(frames=["mozilla::fake::Broker::Join", "mozilla::fake::Broker::Shutdown", "main"])
    assert md.match([r], V, swapped) is None
    # the row's frames are the TOP frames: the same frames lower in the stack do not match
    lower = crash(frames=["main", "mozilla::fake::Broker::Shutdown", "mozilla::fake::Broker::Join"])
    assert md.match([r], V, lower) is None


def test_a_crash_with_fewer_frames_than_the_row_is_a_miss():
    r = row(signature=sig(thread=None))
    assert md.match([r], V, crash(frames=["mozilla::fake::Broker::Shutdown", "mozilla::fake::Broker::Join"])) is r
    assert md.match([r], V, crash(frames=["mozilla::fake::Broker::Shutdown"])) is None
    assert md.match([r], V, {k: v for k, v in crash().items() if k != "frames"}) is None


def test_a_crash_with_no_thread_misses_a_row_that_names_one():
    r = row(signature=sig(frames=None))
    assert md.match([r], V, crash()) is r
    assert md.match([r], V, {k: v for k, v in crash().items() if k != "thread"}) is None


def test_a_row_is_never_a_pattern():
    # a regular expression or a wildcard in the row is plain text, compared for equality
    assert md.match([row(signature=sig(frames=None, thread="FS.*"))], V, crash()) is None
    assert md.match([row(signature=sig(frames=None, thread="*"))], V, crash()) is None
    assert md.match([row(signature=sig(frames=None, thread="FS.*"))], V, crash(thread="FS.*")) is not None
    # substrings do not match either
    assert md.match([row(signature=sig(frames=None, thread="FSBrok"))], V, crash()) is None


def test_the_first_row_that_holds_is_the_match_and_a_malformed_row_never_matches():
    first, second = row(id="D30", signature=sig(thread="Elsewhere", frames=None)), row(id="D31")
    assert md.match([first, second], V, crash())["id"] == "D31"
    broken = row(id="D29")
    del broken["why"]
    assert md.match([broken], V, crash()) is None       # the row is malformed
    assert md.match([row(id="D29")], V, crash()) is not None  # the same row, well formed


@pytest.mark.parametrize("bad", [{"phase": "run", "frames": ["x"]}, ["not", "an", "object"], {"process": "parent", "phase": "exit", "frames": "x"},
                                 {"process": "parent", "phase": "exit", "extra": 1}])
def test_a_crash_record_that_is_not_a_record_cannot_be_judged(bad):
    assert md.match([row()], V, crash()) is not None
    with pytest.raises(md.CannotRun):
        md.match([row()], V, bad)


# --------------------------------------------------------------------------------------------- 2. range


@pytest.mark.parametrize("rng,version,holds", [
    ({"from": "159.0", "to": "159.*"}, "159.0", True),       # `from` is included
    ({"from": "159.0", "to": "159.*"}, "158.9", False),      # just before `from`
    ({"from": "159.0", "to": "159.*"}, "159.7", True),
    ({"from": "159.0", "to": "159.*"}, "159.0.1", True),     # a patch version counts as its minor
    ({"from": "159.0", "to": "159.*"}, "160.0", False),      # past every minor of 159
    ({"from": "159.0", "to": "159.2"}, "159.2.1", True),     # `to` is included
    ({"from": "159.0", "to": "159.2"}, "159.3", False),
    ({"from": "159.1", "to": "159.1"}, "159.1", True),       # a single release
    ({"from": "159.1", "to": "159.1"}, "159.0", False),
    ({"from": "158.0", "to": "160.*"}, "159.4", True),       # several majors
    ({"from": "158.0", "to": "160.*"}, "161.0", False),
], ids=lambda v: str(v))
def test_the_range_edges(tmp_path, capsys, rng, version, holds):
    r = row(firefox=rng)
    found = md.problems([r], version)
    if holds:
        assert found == []
        assert md.match([r], version, crash()) is r
    else:
        assert len(found) == 1 and "does not contain the engine under test (%s)" % version in found[0]
        assert md.match([r], version, crash()) is None  # a row out of range cannot match, even with the exact signature


def test_a_row_out_of_range_is_red_at_check_with_the_fix_and_the_rule(tmp_path, capsys):
    code, out = run(tmp_path, capsys, "check", [row()], version="160.0")
    assert code == 1
    assert "FAIL" in out and "row D31" in out and "does not contain the engine under test (160.0)" in out
    assert "re-justifies the row for this version" in out and "Rule:" in out
    code, out = run(tmp_path, capsys, "check", [row()], version="159.0")  # the positive: the same row holds for its own range
    assert code == 0 and out.startswith("OK ")


def test_a_row_out_of_range_cannot_match_on_the_command_line(tmp_path, capsys):
    code, out = run(tmp_path, capsys, "match", [row()], version="160.0", crash_record=crash())
    assert code == 1 and "no known defect matches: the crash stays red" in out and "does not contain the engine" in out
    code, out = run(tmp_path, capsys, "match", [row()], version="159.3", crash_record=crash())
    assert code == 0


@pytest.mark.parametrize("rng", [{"from": "159", "to": "159.*"}, {"from": "159.0", "to": "159.x"}, {"from": "159.*", "to": "159.*"},
                                 {"from": "160.0", "to": "159.*"}, {"from": "159.0"}, "159.0", None],
                         ids=lambda v: str(v))
def test_a_malformed_range_is_red(rng):
    assert md.problems([row()], V) == []
    found = md.problems([row(firefox=rng)], V)
    assert found and "field 'firefox'" in found[0]


# --------------------------------------------------------------------------------------------- 3. schema


def test_a_valid_file_passes_and_an_empty_one_too():
    assert md.problems([], V) == []
    assert md.problems([row(), row(id="D32", bug="https://bugzilla.mozilla.org/show_bug.cgi?id=1234567")], V) == []


def test_a_duplicate_id_is_red():
    found = md.problems([row(), row()], V)
    assert len(found) == 1 and "the id D31 is also row #0" in found[0] and "row D31" in found[0]
    assert md.problems([row(), row(id="D32")], V) == []


def test_a_signature_must_declare_process_and_phase():
    for missing in ("process", "phase"):
        s = sig()
        del s[missing]
        found = md.problems([row(signature=s)], V)
        assert found and "signature field '%s' is missing" % missing in found[0]
    assert md.problems([row(signature=sig())], V) == []


def test_a_signature_must_declare_a_thread_or_frames():
    for s, ok in ((sig(thread=None, frames=None), False), (sig(frames=None), True), (sig(thread=None), True), (sig(), True)):
        found = md.problems([row(signature=s)], V)
        assert (found == []) is ok, found
        if not ok:
            assert "neither 'thread' nor 'frames'" in found[0]


@pytest.mark.parametrize("sigover,word", [
    ({"phase": "later"}, "'phase'"),
    ({"process": ""}, "'process'"),
    ({"thread": ""}, "'thread'"),
    ({"frames": []}, "'frames'"),
    ({"frames": ["ok", 3]}, "'frames'"),
    ({"frames": "ok"}, "'frames'"),
    ({"reason": ""}, "'reason'"),
    ({"pattern": ".*"}, "unknown signature field"),
])
def test_a_signature_field_that_is_not_well_formed_is_red(sigover, word):
    found = md.problems([row(signature=sig(**sigover))], V)
    assert found and word in found[0]


@pytest.mark.parametrize("field,value,word", [
    ("id", "31", "'id'"),
    ("id", "d31", "'id'"),
    ("bug", "https://example.com/1", "'bug'"),
    ("bug", "bugzilla 12345", "'bug'"),
    ("seen", "yesterday", "'seen'"),
    ("seen", "", "'seen'"),
    ("why", "", "'why'"),
    ("why", "two\nlines", "'why'"),
])
def test_a_field_that_is_not_well_formed_is_red(field, value, word):
    found = md.problems([row(**{field: value})], V)
    assert found and word in found[0]


@pytest.mark.parametrize("field", ["id", "bug", "firefox", "signature", "seen", "why"])
def test_a_missing_field_is_red_and_an_unknown_one_too(field):
    r = row()
    del r[field]
    found = md.problems([r], V)
    assert found and ("field %r is missing" % field) in found[0]
    assert md.problems([row(extra="x")], V) and "unknown field 'extra'" in md.problems([row(extra="x")], V)[0]


def test_a_file_that_is_not_an_array_or_has_a_row_that_is_not_an_object_is_red():
    assert md.problems({"id": "D31"}, V) and "not a JSON array" in md.problems({"id": "D31"}, V)[0]
    found = md.problems(["D31"], V)
    assert found and "row #0" in found[0] and "not an object" in found[0]


def test_every_failure_says_where_what_fix_and_the_rule():
    for line in md.problems([row(why="")], V, name="ci/mozilla-defects.json"):
        assert line.startswith("FAIL ci/mozilla-defects.json row D31: ")
        assert ". Fix: " in line and ". Rule: " in line


def test_the_docstring_carries_the_rule_verbatim():
    question = ("Does the crash match exactly an entry of ci/mozilla-defects.json (D<n>, bug, signature: process type, thread or frame, "
                "exit phase), and does the entry hold for the Firefox version of the engine under test?")
    assert " ".join(md.__doc__.split()).count(question) == 1
    assert md.RULE == question


# --------------------------------------------------------------------------------------------- 4. exit codes


def test_check_exits_0_and_1(tmp_path, capsys):
    assert run(tmp_path, capsys, "check", [])[0] == 0
    assert run(tmp_path, capsys, "check", [row()])[0] == 0
    assert run(tmp_path, capsys, "check", [row(), row()])[0] == 1
    assert run(tmp_path, capsys, "check", {"not": "an array"})[0] == 1


def test_match_exits_0_with_the_defect_and_1_without(tmp_path, capsys):
    code, out = run(tmp_path, capsys, "match", [row()], crash_record=crash())
    assert code == 0
    assert out.strip() == "MATCHED D31 (not filed): the broker thread is joined after its owner is gone, in the stock browser too"
    code, out = run(tmp_path, capsys, "match", [row(bug="https://bugzilla.mozilla.org/show_bug.cgi?id=42")], crash_record=crash())
    assert code == 0 and out.startswith("MATCHED D31 (https://bugzilla.mozilla.org/show_bug.cgi?id=42): ")
    code, out = run(tmp_path, capsys, "match", [row()], crash_record=crash(process="gpu"))
    assert code == 1
    assert "no known defect matches: the crash stays red" in out and '"process": "gpu"' in out
    code, out = run(tmp_path, capsys, "match", [], crash_record=crash())  # the core's list is empty: every crash stays red
    assert code == 1 and "no known defect matches" in out


def test_match_on_a_file_with_a_problem_stays_red(tmp_path, capsys):
    code, out = run(tmp_path, capsys, "match", [row(), row()], crash_record=crash())
    assert code == 1 and "FAIL" in out and "no known defect matches" in out


def test_cannot_run_exits_2_and_never_0(tmp_path, capsys):
    ok = _file(tmp_path, [row()])
    assert run(tmp_path, capsys, "check", ok)[0] == 0                                           # the positive
    code, out = run(tmp_path, capsys, "check", str(tmp_path / "missing.json"))
    assert code == 2 and "cannot run" in out and "cannot be read" in out
    code, out = run(tmp_path, capsys, "check", _file(tmp_path, "{not json", "bad.json"))
    assert code == 2 and "is not JSON" in out
    for version in ("", "159", "x.y", "159.0.x", "v159.0", "159.0 "):
        code, out = run(tmp_path, capsys, "check", ok, version=version)
        assert code == 2 and "not major.minor" in out, version
    assert run(tmp_path, capsys, "check", ok, version="159.0.1")[0] == 0
    assert run(tmp_path, capsys, "match", ok, crash_record=crash())[0] == 0                     # the positive
    code, out = run(tmp_path, capsys, "match", ok, crash_record=str(tmp_path / "no-crash.json"))
    assert code == 2 and "crash record" in out
    code, out = run(tmp_path, capsys, "match", ok, crash_record=_file(tmp_path, "[not json", "c.json"))
    assert code == 2
    code, out = run(tmp_path, capsys, "match", ok, crash_record=["a", "list"])
    assert code == 2 and "not an object" in out
    for line in out.splitlines():
        assert line.startswith("FAIL ") and ". Fix: " in line and ". Rule: " in line


def test_a_usage_error_exits_3(capsys):
    assert md.main(["check", "--file", str(REAL_FILE), "--engine-version", V]) == 0   # the positive
    for argv in ([], ["check"], ["check", "--file", str(REAL_FILE)], ["match", "--file", str(REAL_FILE), "--engine-version", V],
                 ["nonsense"], ["check", "--file", str(REAL_FILE), "--engine-version", V, "--surprise"]):
        with pytest.raises(SystemExit) as stop:
            md.main(argv)
        assert stop.value.code == 3, argv
    capsys.readouterr()


def test_the_script_runs_as_a_command(tmp_path):
    import subprocess
    ok = subprocess.run([sys.executable, str(SCRIPT), "check", "--file", str(REAL_FILE), "--engine-version", V], capture_output=True, text=True)
    assert ok.returncode == 0 and ok.stdout.startswith("OK ")
    bad = subprocess.run([sys.executable, str(SCRIPT), "check", "--file", str(tmp_path / "none.json"), "--engine-version", V],
                         capture_output=True, text=True)
    assert bad.returncode == 2
    usage = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
    assert usage.returncode == 3


# --------------------------------------------------------------------------------------------- 5. verdict


def test_every_crash_matched_and_every_measurement_present_is_not_red():
    red, lines = md.verdict([row()], V, [crash()], True)
    assert red is False
    assert lines == ["MATCHED D31 (not filed): the broker thread is joined after its owner is gone, in the stock browser too"]
    assert md.verdict([row()], V, [], True) == (False, [])  # no crash at all: nothing to excuse, nothing red


def test_a_defect_that_matched_does_not_excuse_a_missing_measurement():
    """The D31-like case: a background task crashes at exit in the broker thread (matched), but a visit has no result."""
    red, lines = md.verdict([row()], V, [crash()], False)
    assert red is True
    assert any(line.startswith("MATCHED D31 ") for line in lines)
    missing = [line for line in lines if line.startswith("FAIL measurements")]
    assert len(missing) == 1
    assert "matched D31" in missing[0] and "excuses the crash only" in missing[0] and "a measurement is missing" in missing[0]
    assert ". Fix: " in missing[0] and ". Rule: " in missing[0]
    # no crash and a measurement missing is red as well: a missing result is never a pass
    red, lines = md.verdict([row()], V, [], False)
    assert red is True and any("a measurement is missing" in line for line in lines)


def test_one_crash_with_no_match_is_red_even_when_another_matched():
    red, lines = md.verdict([row()], V, [crash(), crash(process="gpu")], True)
    assert red is True
    assert lines[0].startswith("MATCHED D31 ")
    assert lines[1].startswith("FAIL crash #1: no known defect matches: the crash stays red")
    assert md.verdict([row()], V, [crash(), crash()], True)[0] is False  # the positive: both match


def test_a_file_with_a_problem_makes_the_verdict_red_even_for_a_matched_crash():
    red, lines = md.verdict([row()], "160.0", [crash()], True)   # the row does not hold for 160.0
    assert red is True and any("does not contain the engine" in line for line in lines)
    assert any(line.startswith("FAIL crash #0: no known defect matches") for line in lines)
    assert md.verdict([row(), row()], V, [crash()], True)[0] is True   # a duplicate id
    assert md.verdict([row()], V, [crash()], True)[0] is False


def test_the_core_list_is_empty_so_every_crash_is_red():
    red, lines = md.verdict(md.load(REAL_FILE), V, [crash()], True)
    assert red is True and lines[0].startswith("FAIL crash #0: no known defect matches")


def test_a_crash_that_is_not_a_record_is_red_in_the_verdict():
    red, lines = md.verdict([row()], V, [{"process": "parent"}], True)
    assert red is True and lines[0].startswith("FAIL crash #0: ") and "no string 'phase'" in lines[0]


def test_the_verdict_names_the_file_it_was_given():
    red, lines = md.verdict([], V, [crash()], True, name="tools/mozilla-defects.json")
    assert red is True and "tools/mozilla-defects.json" in lines[0]


# --------------------------------------------------------------------------------------------- 6. the real file and ci.yml


def seal_engine_version():
    return json.loads(SEAL.read_text(encoding="utf-8"))["upstream_version"]


def test_the_real_list_passes_check_for_the_engine_of_the_seal():
    version = seal_engine_version()
    rows = md.load(REAL_FILE)
    assert md.problems(rows, version) == []
    assert md.main(["check", "--file", str(REAL_FILE), "--engine-version", version]) == 0
    # the file is the plain list, LF, with its trailing newline
    raw = REAL_FILE.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")


def _defects_step(workflow_text):
    jobs = yaml.safe_load(workflow_text)["jobs"]
    return [step for job in jobs.values() for step in job.get("steps", []) if "ci_mozilla_defects.py" in step.get("run", "")]


def _step_problems(workflow_text):
    steps = _defects_step(workflow_text)
    if len(steps) != 1:
        return ["ci.yml has %d step(s) that run ci_mozilla_defects.py; it must have exactly one" % len(steps)]
    run_text = steps[0]["run"]
    out = []
    if "git show origin/main:scripts/ci_mozilla_defects.py" not in run_text:
        out.append("the checker is not read from origin/main")
    if "exit 1" not in run_text:
        out.append("the step does not fail when main lacks the checker")
    if "check --file ci/mozilla-defects.json --engine-version" not in run_text:
        out.append("the step does not run `check` on ci/mozilla-defects.json for an engine version")
    if "src/invisible_core/seal.json" not in run_text or "upstream_version" not in run_text:
        out.append("the engine version is not read from the seal")
    return out


def test_ci_yml_runs_check_on_the_list_with_the_checker_of_main():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert _step_problems(text) == []
    (step,) = _defects_step(text)
    assert step.get("if") == "matrix.os == 'ubuntu-latest' && matrix.python == '3.12'"   # one leg, like the registry step
    # the old ci.yml (the step is gone, or it reads the checker from the branch) is red
    assert _step_problems(text.replace("ci_mozilla_defects.py", "nothing.py")) != []
    assert _step_problems(text.replace("git show origin/main:scripts/ci_mozilla_defects.py", "cat scripts/ci_mozilla_defects.py")) != []
    assert _step_problems(text.replace("check --file ci/mozilla-defects.json", "check --file ci/other.json")) != []


def test_a_signature_may_name_a_set_of_phases_and_matches_only_those():
    """A process that ends by itself (a background task) can die at its own exit while the browser is in any phase: the wrapper's oracle dates a core
    against the browser's close, so D31 (the FSBroker thread of a -backgroundtask) came as `run` there (playwright PR 601, run 47700941455) and as `exit`
    in the series' gtest legs. The row names both; a phase it does not name is still a miss."""
    both = [row(signature=sig(phase=["run", "exit"]))]
    assert md.problems(both, V) == []
    assert md.match(both, V, crash(phase="run"))["id"] == "D31"
    assert md.match(both, V, crash(phase="exit"))["id"] == "D31"
    assert md.match(both, V, crash(phase="startup")) is None
    assert md.match([row()], V, crash(phase="run")) is None, "a row with one phase still matches that phase only"


@pytest.mark.parametrize("phase", [[], ["run"], ["run", "run"], ["run", "bogus"], ["run", 3], "run,exit", {"run": 1}])
def test_a_set_of_phases_is_two_or_more_distinct_known_phases(phase):
    found = md.problems([row(signature=sig(phase=phase))], V)
    assert found and "'phase'" in found[0]
