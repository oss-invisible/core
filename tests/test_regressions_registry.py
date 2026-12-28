"""scripts/ci_regressions.py is the checker of the regression registry (rule ci-14): `check` is red on every schema problem (each field, a
duplicate id, a narrower os with no why_os), on a row lost or changed against main, on a rename with no `replaced` or with one whose old id
is still collected, on an id that pytest does not collect, on a row that no suite covers and on a gtest id that no declared file holds, and
only then; `candidate` is red on a row with no result, a failed or skipped case, and ignores a row of the other os. The test files are small
real trees in tmp_path (pytest really collects them); the junit files are written by hand. No network."""
import importlib.util
import inspect
import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_regressions.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _load():
    spec = importlib.util.spec_from_file_location("ci_regressions_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


reg = _load()

RULE = "Rule: ci-14 regression registry"
X = "tests/test_x.py::test_y"
P = "tests/test_x.py::test_p"
FIX = "oss-invisible/core@" + "a" * 40


def row(test=X, **kw):
    base = {"test": test, "defect": "a click was delivered twice", "fix": FIX,
            "pr": "oss-invisible/core#12", "added": "2026-11-25"}
    base.update(kw)
    return {k: v for k, v in base.items() if v is not None}


@pytest.fixture
def tree(tmp_path):
    """A small repository: tests/test_x.py has test_y and a parametrized test_p; a suite file covers it."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(
        "\n".join(["import pytest", "", "def test_y():", "    pass", "", "@pytest.mark.parametrize('v', ['a', 'b'])", "def test_p(v):",
                   "    pass", ""]), encoding="utf-8")
    (tmp_path / "tests" / "test_z.py").write_text("def test_q():\n    pass\n", encoding="utf-8")
    return tmp_path


def _write(path, data):
    Path(path).write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def run_check(tree, capsys, rows, main=None, suites=None, declared=(), tree_root=None, root=None):
    argv = ["check", "--registry", _write(tree / "r.json", rows), "--root", str(root or tree), "--python", sys.executable]
    if main is not None:
        argv += ["--main-registry", _write(tree / "m.json", main) if main != "absent" else str(tree / "nothing.json")]
    if suites is not None:
        argv += ["--suites", _write(tree / "suites.json", suites)]
    for d in declared:
        argv += ["--declared", d]
    if tree_root is not None:
        argv += ["--tree-root", str(tree_root)]
    code = reg.main(argv)
    return code, capsys.readouterr().out


def red(out, *needles):
    lines = [ln for ln in out.splitlines() if ln.startswith("FAIL ")]
    assert lines and all(ln.endswith(RULE) and ". Fix: " in ln for ln in lines), out
    for n in needles:
        assert any(n in ln for ln in lines), (n, out)
    return lines


# -------------------------------------------------------------------- schema


def test_a_valid_registry_is_green(tree, capsys):
    code, out = run_check(tree, capsys, [row(X), row(P, os=["linux"], why_os="needs a shell")])
    assert code == 0 and out.startswith("OK ci_regressions check: 2 row(s)"), out


def test_an_empty_registry_is_green(tree, capsys):
    code, out = run_check(tree, capsys, [])
    assert code == 0 and "0 row(s)" in out


@pytest.mark.parametrize("field,value", [
    ("test", "not a test id"), ("test", 7), ("test", "gtest:NoDot"), ("test", "tests/test_x.py"),
    ("defect", ""), ("defect", "two\nlines"), ("defect", 3),
    ("fix", "oss-invisible/core@abc"), ("fix", "oss-invisible/core@" + "A" * 40), ("fix", "core@" + "a" * 40),
    ("red_on_old", "oss-invisible/core/actions/runs/x"), ("red_on_old", "https://github.com/o/r/actions/runs/1"),
    ("red_kind", "other"), ("pr", "oss-invisible/core/12"), ("pr", 12),
    ("added", "25/11/2026"), ("added", "2026-13-40"), ("os", []), ("os", ["macos"]), ("os", "linux"), ("os", ["linux", "linux"]),
    ("replaced", {"old": X, "why": "w"}), ("replaced", "x"), ("replaced", {"old": "zzz", "why": "w", "pr": "o/r#1"}),
    ("replaced", {"old": X, "why": "", "pr": "o/r#1"}), ("replaced", {"old": X, "why": "w", "pr": "o/r"}),
    ("surprise", 1),
])
def test_a_bad_field_is_red(tree, capsys, field, value):
    code, out = run_check(tree, capsys, [row(**{field: value})])
    assert code == 1
    red(out, field if field != "surprise" else "unknown field")


@pytest.mark.parametrize("field", ["defect", "fix", "pr", "added"])
def test_a_missing_field_is_red(tree, capsys, field):
    code, out = run_check(tree, capsys, [row(**{field: None})])
    assert code == 1
    red(out, "field %r is missing" % field)


def test_every_valid_form_of_every_field_is_green(tree, capsys):
    rows = [row(X, red_on_old="oss-invisible/core/actions/runs/9/job/10", red_kind="defect-run", os=["windows", "linux"]),
            row("tree:tests/test_x.py::test_p[a]"), row("gtest:Suite.Name"), row("gtest:Suite.Name/3"), row("xpcshell:dom/x/test_a.js")]
    code, out = run_check(tree, capsys, rows)
    assert code == 0, out


def test_the_registry_that_is_not_an_array_is_red(tree, capsys):
    code, out = run_check(tree, capsys, {"test": X})
    assert code == 1
    red(out, "not a JSON array")


def test_a_registry_that_is_not_json_is_red(tree, capsys):
    (tree / "r.json").write_text("[", encoding="utf-8")
    code = reg.main(["check", "--registry", str(tree / "r.json"), "--root", str(tree)])
    assert code == 1
    red(capsys.readouterr().out, "not valid JSON")


def test_a_row_that_is_not_an_object_is_red(tree, capsys):
    code, out = run_check(tree, capsys, [X])
    assert code == 1
    red(out, "not an object")


def test_a_duplicate_id_is_red(tree, capsys):
    code, out = run_check(tree, capsys, [row(X), row(X, defect="another")])
    assert code == 1
    red(out, "appears twice")


def test_a_narrower_os_needs_a_why(tree, capsys):
    code, out = run_check(tree, capsys, [row(X, os=["linux"])])
    assert code == 1
    red(out, "'why_os' is missing")
    code, out = run_check(tree, capsys, [row(X, os=["linux"], why_os="  ")])
    assert code == 1
    red(out, "'why_os' is missing")
    code, out = run_check(tree, capsys, [row(X, os=["windows"], why_os="a Windows-only API")])
    assert code == 0, out
    code, out = run_check(tree, capsys, [row(X, os=["linux", "windows"])])
    assert code == 0, out


# -------------------------------------------------------------------- against main


def test_the_registry_that_grows_is_green(tree, capsys):
    code, out = run_check(tree, capsys, [row(X), row(P)], main=[row(X)])
    assert code == 0 and "1 row(s) of main kept" in out, out


def test_a_new_row_at_the_end_is_red_and_in_the_place_of_its_file_is_green(tree, capsys):
    q = "tests/test_z.py::test_q"
    code, out = run_check(tree, capsys, [row(X), row(q), row(P)], main=[row(X), row(q)])
    assert code == 0, "a repository without the tool is not held to the places: " + out
    assert "places of new rows NOT checked (--root has no scripts/registry_row.py) for %s" % tree.name in out, out
    (tree / "scripts").mkdir()
    (tree / "scripts" / "registry_row.py").write_text("", encoding="utf-8")
    code, out = run_check(tree, capsys, [row(X), row(q), row(P)], main=[row(X), row(q)])
    assert code == 1
    red(out, "a new row appended at the end of the registry", "--move '%s' --write" % P)
    code, out = run_check(tree, capsys, [row(X), row(P), row(q)], main=[row(X), row(q)])
    assert code == 0 and "places of new rows checked for %s" % tree.name in out, out


def test_this_repository_has_the_tool_that_turns_the_places_on():
    assert (ROOT / "scripts" / "registry_row.py").is_file(), "without it the check of the places is off"


def test_a_new_row_whose_place_is_the_end_is_green_there(tree, capsys):
    q = "tests/test_z.py::test_q"
    (tree / "scripts").mkdir()
    (tree / "scripts" / "registry_row.py").write_text("", encoding="utf-8")
    code, out = run_check(tree, capsys, [row(X), row(q)], main=[row(X)])
    assert code == 0, out


@pytest.mark.parametrize("indent", [1, 2])
def test_the_tool_writes_a_row_in_its_place_and_moves_one(tmp_path, indent):
    q = "tests/test_z.py::test_q"
    registry = tmp_path / "r.json"
    before = json.dumps([row(X), row(q)], indent=indent) + "\n"
    registry.write_bytes(before.encode("utf-8"))
    new = _write(tmp_path / "new.json", row(P))
    tool = [sys.executable, "-I", str(ROOT / "scripts" / "registry_row.py"), str(registry)]
    subprocess.run(tool + [new], check=True, capture_output=True)
    assert registry.read_bytes() == before.encode("utf-8"), "without --write the file is left alone"
    subprocess.run(tool + [new, "--write"], check=True, capture_output=True)
    assert registry.read_bytes().decode("utf-8") == json.dumps([row(X), row(P), row(q)], indent=indent) + "\n"
    registry.write_bytes((json.dumps([row(X), row(q), row(P)], indent=indent) + "\n").encode("utf-8"))
    subprocess.run(tool + ["-", "--move", P, "--write"], check=True, capture_output=True)
    assert [r["test"] for r in json.loads(registry.read_text(encoding="utf-8"))] == [X, P, q]


def test_a_row_lost_against_main_is_red(tree, capsys):
    code, out = run_check(tree, capsys, [row(X)], main=[row(X), row(P)])
    assert code == 1
    red(out, "the row of %s is lost" % P)


def test_a_field_changed_against_main_is_red(tree, capsys):
    code, out = run_check(tree, capsys, [row(X, defect="changed")], main=[row(X)])
    assert code == 1
    red(out, "a row of main changed (defect)")


def test_a_field_added_against_main_is_red(tree, capsys):
    code, out = run_check(tree, capsys, [row(X, os=["linux"], why_os="x")], main=[row(X)])
    assert code == 1
    red(out, "changed (os, why_os)")


def test_a_main_registry_that_is_not_on_main_yet_is_skipped_and_said(tree, capsys):
    code, out = run_check(tree, capsys, [row(X)], main="absent")
    assert code == 0 and "no registry on main yet" in out, out


def test_a_main_registry_that_is_broken_is_red(tree, capsys):
    (tree / "m.json").write_text("{}", encoding="utf-8")
    code = reg.main(["check", "--registry", _write(tree / "r.json", [row(X)]), "--main-registry", str(tree / "m.json"),
                     "--root", str(tree), "--python", sys.executable])
    assert code == 1
    red(capsys.readouterr().out, "main registry")


def test_a_renamed_test_without_replaced_is_red(tree, capsys):
    old = "tests/test_x.py::test_gone"
    code, out = run_check(tree, capsys, [row(X)], main=[row(old)])
    assert code == 1
    red(out, "the row of %s is lost" % old)


def test_a_renamed_test_with_replaced_and_the_old_id_gone_is_green(tree, capsys):
    old = "tests/test_x.py::test_gone"
    rep = {"old": old, "why": "the test was split", "pr": "oss-invisible/core#30"}
    code, out = run_check(tree, capsys, [row(X, replaced=rep)], main=[row(old)])
    assert code == 0, out


def test_a_renamed_test_with_replaced_and_the_old_id_still_collected_is_red(tree, capsys):
    rep = {"old": P, "why": "the test was split", "pr": "oss-invisible/core#30"}
    code, out = run_check(tree, capsys, [row(X, replaced=rep)], main=[row(P)])
    assert code == 1
    red(out, "it replaces %s, and that id is still collected" % P)


def test_a_replaced_row_that_also_changes_another_field_is_red(tree, capsys):
    old = "tests/test_x.py::test_gone"
    rep = {"old": old, "why": "split", "pr": "oss-invisible/core#30"}
    code, out = run_check(tree, capsys, [row(X, replaced=rep, defect="other")], main=[row(old)])
    assert code == 1
    red(out, "also changed defect")


def test_a_replaced_old_file_that_is_gone_counts_as_gone(tree, capsys):
    old = "tests/test_deleted.py::test_old"
    rep = {"old": old, "why": "moved", "pr": "oss-invisible/core#30"}
    code, out = run_check(tree, capsys, [row(X, replaced=rep)], main=[row(old)])
    assert code == 0, out


# -------------------------------------------------------------------- collected


def test_an_uncollected_id_is_red_and_does_not_hide_the_others(tree, capsys):
    code, out = run_check(tree, capsys, [row(X), row("tests/test_x.py::test_missing"), row("tests/test_none.py::test_a")])
    assert code == 1
    lines = red(out, "test_missing", "test_none.py")
    assert len(lines) == 2 and not any("(%s)" % X in ln for ln in lines), out


def test_a_parametrized_id_is_collected_with_and_without_brackets(tree, capsys):
    code, out = run_check(tree, capsys, [row(P), row(P + "[a]")])
    assert code == 0, out
    code, out = run_check(tree, capsys, [row(P + "[zzz]")])
    assert code == 1
    red(out, "not collected")


def _fake_pytest(monkeypatch, commands, not_found=()):
    """Stands in for `python -m pytest --collect-only`: records every command line the checker builds and answers like pytest (the ids it
    is given are collected; an id in not_found aborts the run with exit 4 and `ERROR: not found`)."""
    def fake_run(cmd, **kwargs):
        commands.append(list(cmd))
        args = cmd[cmd.index("--rootdir") + 2:]
        gone = [a for a in args if a in not_found]
        if gone:
            return subprocess.CompletedProcess(cmd, 4, "", "ERROR: not found: %s\n" % gone[0])
        return subprocess.CompletedProcess(cmd, 0, "\n".join(args) + "\n", "")

    monkeypatch.setattr(reg.subprocess, "run", fake_run)


def _many_ids(n=400):
    return ["tests/test_a_regression_with_a_long_descriptive_file_name_%04d.py::test_the_case_with_a_long_name_%04d" % (i, i) for i in range(n)]


def test_the_checker_never_builds_a_command_line_over_the_windows_limit(monkeypatch, tmp_path):
    ids = _many_ids()
    assert sum(len(i) + 1 for i in ids) > 32767, "the ids alone must be over the limit of CreateProcess"
    commands = []
    _fake_pytest(monkeypatch, commands)
    found, missing, errors = reg.collect(ids, sys.executable, tmp_path)
    assert commands and all(len(subprocess.list2cmdline(c)) < 32767 for c in commands), [len(subprocess.list2cmdline(c)) for c in commands]
    assert found == set(ids) and not missing and not errors


def test_an_id_not_found_in_one_piece_of_a_long_list_does_not_hide_the_others(monkeypatch, tmp_path):
    ids = _many_ids()
    gone = ids[-1]
    commands = []
    _fake_pytest(monkeypatch, commands, not_found={gone})
    found, missing, errors = reg.collect(ids, sys.executable, tmp_path)
    assert missing == {gone} and found == set(ids) - {gone} and not errors
    assert all(len(subprocess.list2cmdline(c)) < 32767 for c in commands)


def test_a_file_that_does_not_import_is_red(tree, capsys):
    (tree / "tests" / "test_x.py").write_text("import nothing_here_at_all\n\ndef test_y():\n    pass\n", encoding="utf-8")
    code, out = run_check(tree, capsys, [row(X)])
    assert code == 1
    red(out, "collect")


def test_a_tree_id_is_collected_in_the_tree_root_when_given(tree, capsys, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    (other / "tests").mkdir()
    (other / "tests" / "test_w.py").write_text("def test_v():\n    pass\n", encoding="utf-8")
    code, out = run_check(tree, capsys, [row("tree:tests/test_w.py::test_v")], tree_root=other)
    assert code == 0, out
    code, out = run_check(tree, capsys, [row("tree:tests/test_w.py::test_nope")], tree_root=other)
    assert code == 1
    red(out, "other tree")
    code, out = run_check(tree, capsys, [row("tree:tests/test_w.py::test_nope")])  # no --tree-root: not checked here
    assert code == 0, out


# -------------------------------------------------------------------- gtest, xpcshell


def test_a_gtest_id_in_a_declared_file_is_green_and_absent_is_red(tree, capsys):
    decl = tree / "tests.txt"
    decl.write_text("TEST(Suite, Name)\nSuite.Name\nxpcshell: dom/x/test_a.js\n", encoding="utf-8")
    code, out = run_check(tree, capsys, [row("gtest:Suite.Name"), row("xpcshell:dom/x/test_a.js")], declared=[str(decl)])
    assert code == 0, out
    code, out = run_check(tree, capsys, [row("gtest:Suite.Other"), row("xpcshell:dom/x/test_b.js")], declared=[str(decl)])
    assert code == 1
    assert len(red(out, "Suite.Other", "test_b.js")) == 2
    code, out = run_check(tree, capsys, [row("gtest:Suite.Other")])  # no --declared: not checked
    assert code == 0, out


# -------------------------------------------------------------------- suites


SUITE = [{"name": "unit", "tests": ["tests/test_x.py"]}, {"name": "one", "tests": ["tests/test_z.py::test_q"]}]


def test_a_row_in_a_suite_is_green(tree, capsys):
    code, out = run_check(tree, capsys, [row(X), row(P + "[a]"), row("tests/test_z.py::test_q")], suites=SUITE)
    assert code == 0, out


def test_a_row_in_no_suite_is_red(tree, capsys):
    (tree / "tests" / "test_z.py").write_text("def test_q():\n    pass\n\ndef test_r():\n    pass\n", encoding="utf-8")
    code, out = run_check(tree, capsys, [row("tests/test_z.py::test_r")], suites=SUITE)
    assert code == 1
    red(out, "no round runs it")


def test_a_directory_entry_covers_the_files_under_it(tree, capsys):
    code, out = run_check(tree, capsys, [row(X)], suites=[{"tests": ["tests/"]}])
    assert code == 0, out


def test_a_broken_suites_file_is_red(tree, capsys):
    code, out = run_check(tree, capsys, [row(X)], suites={"tests": []})
    assert code == 1
    red(out, "suites file")


# -------------------------------------------------------------------- candidate


def _junit(path, cases):
    body = "".join('<testcase classname="%s" name="%s" time="0.1">%s</testcase>' % c for c in cases)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text('<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="s">%s</testsuite></testsuites>' % body,
                          encoding="utf-8")


PASS = ""
FAIL = '<failure message="f">x</failure>'
SKIP = '<skipped type="pytest.skip" message="s"/>'


def run_candidate(tmp_path, capsys, rows, *, os="linux", extra=()):
    rows_file = _write(tmp_path / "rows.json", rows)
    code = reg.main(["candidate", "--registry", rows_file, "--junit-dir", str(tmp_path / "junit"), "--os", os, *extra])
    return code, capsys.readouterr().out


def test_a_candidate_with_the_test_passed_is_green(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_y", PASS)])
    code, out = run_candidate(tmp_path, capsys, [row(X)])
    assert code == 0 and out.startswith("OK ci_regressions candidate: 1 regression test(s)"), out


def test_a_candidate_that_has_no_result_is_red(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_other", PASS)])
    code, out = run_candidate(tmp_path, capsys, [row(X)])
    assert code == 1
    red(out, "no result in this candidate")


def test_a_candidate_with_no_junit_is_red(tmp_path, capsys):
    (tmp_path / "junit").mkdir()
    code, out = run_candidate(tmp_path, capsys, [row(X)])
    assert code == 1
    red(out, "no junit file")


def test_a_failure_in_one_junit_and_a_pass_in_another_is_red(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_y", PASS)])
    _junit(tmp_path / "junit" / "sub" / "b.xml", [("tests.test_x", "test_y", FAIL)])
    code, out = run_candidate(tmp_path, capsys, [row(X)])
    assert code == 1
    red(out, "did not pass", "failed")


def test_a_skipped_test_is_red(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_y", SKIP)])
    code, out = run_candidate(tmp_path, capsys, [row(X)])
    assert code == 1
    red(out, "skipped")


def test_a_row_for_windows_only_is_ignored_on_linux_and_judged_on_windows(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_other", PASS)])
    only = row(X, os=["windows"], why_os="a Windows-only API")
    code, out = run_candidate(tmp_path, capsys, [only], os="linux")
    assert code == 0 and "0 regression test(s)" in out, out
    code, out = run_candidate(tmp_path, capsys, [only], os="windows")
    assert code == 1
    red(out, "no result")


def test_a_parametrized_row_needs_every_case_to_pass(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_p[a]", PASS), ("tests.test_x", "test_p[b]", PASS)])
    code, out = run_candidate(tmp_path, capsys, [row(P)])
    assert code == 0, out
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_p[a]", PASS), ("tests.test_x", "test_p[b]", FAIL)])
    code, out = run_candidate(tmp_path, capsys, [row(P)])
    assert code == 1
    red(out, "failed")


def test_a_gtest_and_an_xpcshell_row_match_the_junit_names(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("Suite", "Name", PASS), ("xpcshell", "dom/x/test_a.js", PASS), ("Suite", "Bad", FAIL)])
    rows = [row("gtest:Suite.Name"), row("xpcshell:dom/x/test_a.js")]
    code, out = run_candidate(tmp_path, capsys, rows)
    assert code == 0, out
    code, out = run_candidate(tmp_path, capsys, rows + [row("gtest:Suite.Bad"), row("gtest:Suite.Absent")])
    assert code == 1
    assert len(red(out, "Suite.Bad", "Suite.Absent")) == 2


def _gtest_json(path, cases, *, suite="Suite"):
    """A report as `GTEST_OUTPUT=json:` writes it: `cases` is a list of (name, extra fields of the testcase)."""
    body = [dict({"name": n, "status": "RUN", "result": "COMPLETED", "classname": suite}, **extra) for n, extra in cases]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"name": "AllTests", "testsuites": [{"name": suite, "testsuite": body}]}), encoding="utf-8")


def test_a_gtest_row_is_found_in_the_gtest_json_report_when_there_is_no_junit(tmp_path, capsys):
    _gtest_json(tmp_path / "junit" / "gtest-reports-linux" / "Suite.json", [("Name", {})])
    code, out = run_candidate(tmp_path, capsys, [row("gtest:Suite.Name")])
    assert code == 0 and out.startswith("OK ci_regressions candidate: 1 regression test(s)") and "1 junit file(s)" in out, out
    code, out = run_candidate(tmp_path, capsys, [row("gtest:Suite.Absent")])
    assert code == 1
    red(out, "no result in this candidate")


def test_a_gtest_json_testcase_with_failures_is_red_as_failed(tmp_path, capsys):
    _gtest_json(tmp_path / "junit" / "Suite.json", [("Name", {"failures": [{"failure": "Expected equality"}]})])
    code, out = run_candidate(tmp_path, capsys, [row("gtest:Suite.Name")])
    assert code == 1
    red(out, "did not pass", "failed")


@pytest.mark.parametrize("extra, said", [({"result": "SKIPPED"}, "skipped"),
                                         ({"status": "NOTRUN", "result": "COMPLETED"}, "not run"),
                                         ({"result": "SUPPRESSED"}, "not run"),
                                         ({"result": "INTERRUPTED"}, "interrupted")])
def test_a_gtest_json_testcase_that_is_skipped_or_not_run_is_red_as_a_skip_is(tmp_path, capsys, extra, said):
    _gtest_json(tmp_path / "junit" / "Suite.json", [("Name", extra)])
    code, out = run_candidate(tmp_path, capsys, [row("gtest:Suite.Name")])
    assert code == 1
    red(out, "did not pass", said)


def test_a_gtest_json_report_that_is_cut_is_red_and_a_json_that_is_not_a_report_is_not_read(tmp_path, capsys):
    _gtest_json(tmp_path / "junit" / "Suite.json", [("Name", {})])
    (tmp_path / "junit" / "other.json").write_text('{"version": 1}', encoding="utf-8")
    code, out = run_candidate(tmp_path, capsys, [row("gtest:Suite.Name")])
    assert code == 0 and "1 junit file(s)" in out, out
    (tmp_path / "junit" / "cut.json").write_text('{"testsuites": [{"na', encoding="utf-8")
    code, out = run_candidate(tmp_path, capsys, [row("gtest:Suite.Name")])
    assert code == 1
    red(out, "cut.json", "not readable")


def test_the_junit_and_the_gtest_json_of_one_candidate_are_read_together(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_y", PASS), ("Other", "Name", PASS)])
    _gtest_json(tmp_path / "junit" / "Suite.json", [("Name", {})])
    rows = [row(X), row("gtest:Suite.Name"), row("gtest:Other.Name")]
    code, out = run_candidate(tmp_path, capsys, rows)
    assert code == 0 and "3 regression test(s)" in out and "2 junit file(s)" in out, out
    _gtest_json(tmp_path / "junit" / "Suite.json", [("Name", {"failures": [{"failure": "x"}]})])
    code, out = run_candidate(tmp_path, capsys, rows)
    assert code == 1
    assert len(red(out, "Suite.Name")) == 1


def test_a_registry_prefix_maps_its_rows_to_a_folder_of_the_junit(tmp_path, capsys):
    """The prefix belongs to the registry the row sits in, not to the repository of its fix: an engine fix proven by a wrapper test."""
    _junit(tmp_path / "junit" / "a.xml", [("wrapper.tests.test_x", "test_y", PASS)])
    other_fix = row(X, fix="oss-invisible/engine@" + "b" * 40)
    rows_file = _write(tmp_path / "rows.json", [other_fix])
    base = ["candidate", "--junit-dir", str(tmp_path / "junit"), "--os", "linux"]
    assert reg.main(base + ["--registry", rows_file]) == 1
    red(capsys.readouterr().out, "no result")
    assert reg.main(base + ["--registry", rows_file + "=wrapper/"]) == 0
    capsys.readouterr()
    assert reg.main(base + ["--registry", rows_file + "=core/"]) == 1  # another registry's prefix does not apply
    capsys.readouterr()


def test_a_tree_row_is_looked_up_without_its_prefix(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_w", "test_v", PASS)])
    code, out = run_candidate(tmp_path, capsys, [row("tree:tests/test_w.py::test_v")])
    assert code == 0, out


def test_a_candidate_reads_several_registries(tmp_path, capsys):
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_y", PASS)])
    a = _write(tmp_path / "a.json", [row(X)])
    b = _write(tmp_path / "b.json", [row("tests/test_z.py::test_q")])
    code = reg.main(["candidate", "--registry", a, "--registry", b, "--junit-dir", str(tmp_path / "junit"), "--os", "linux"])
    out = capsys.readouterr().out
    assert code == 1
    red(out, "test_q")


# -------------------------------------------------------------------- candidate --renames (a row of main renamed by the branch is judged by its heir)

Y = "tests/test_x.py::test_renamed"
W = "tests/test_x.py::test_new_on_the_branch"
REPLACED = {"old": X, "why": "the test got a better name", "pr": "oss-invisible/core#13"}


def run_renames(tmp_path, main_rows, branch_rows, results, *, extra=None, origin=None):
    """`candidate --renames` as the workflow calls it: a sub-process, the registries and the junit written in tmp_path."""
    import os
    import subprocess
    tmp_path.mkdir(parents=True, exist_ok=True)
    if origin is not None:
        _checkout_of(tmp_path, origin)
    _write(tmp_path / "main.json", main_rows)
    if branch_rows is not None:
        _write(tmp_path / "branch.json", branch_rows)
    _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", name, outcome) for name, outcome in results])
    argv = [sys.executable, str(SCRIPT), "candidate", "--registry", str(tmp_path / "main.json"), "--junit-dir", str(tmp_path / "junit"),
            "--os", "linux", *(extra if extra is not None else ["--renames", "%s=%s" % (tmp_path / "main.json", tmp_path / "branch.json")])]
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    return done.returncode, done.stdout


def test_a_valid_rename_is_judged_by_the_heirs_result(tmp_path):
    code, out = run_renames(tmp_path, [row(X)], [row(Y, replaced=REPLACED)], [("test_renamed", PASS)])
    assert code == 0, out
    assert "OK ci_regressions candidate: 1 regression test(s) passed for linux" in out
    assert "%s: judged by its heir %s" % (X, Y) in out
    code, out = run_renames(tmp_path / "failed", [row(X)], [row(Y, replaced=REPLACED)], [("test_renamed", FAIL)])
    assert code == 1 and "it did not pass in this candidate" in out and "the result of %s, the heir of %s" % (Y, X) in out, out
    red(out)


def test_a_rename_that_changes_another_field_is_red(tmp_path):
    changed = row(Y, defect="another defect", replaced=REPLACED)
    code, out = run_renames(tmp_path, [row(X)], [changed], [("test_renamed", PASS)])
    assert code == 1, out
    lines = red(out, "no result in this candidate", "is refused: the row that replaces %s also changed defect" % X)
    assert len(lines) == 1 and lines[0].startswith("FAIL %s (os linux)" % X) and "OK ci_regressions" not in out
    code, out = run_renames(tmp_path / "again", [row(X)], [row(Y, replaced={"old": X, "why": "x"})], [("test_renamed", PASS)])
    assert code == 1 and "no result in this candidate" in out and "OK ci_regressions" not in out, out


def test_a_rename_without_the_result_of_the_heir_is_red(tmp_path):
    code, out = run_renames(tmp_path, [row(X)], [row(Y, replaced=REPLACED)], [("test_other", PASS)])
    assert code == 1, out
    lines = red(out, "no result in this candidate for %s, the heir of %s" % (Y, X))
    assert len(lines) == 1 and "OK ci_regressions" not in out
    # the result of the old id does not stand in for the heir's: the old test is gone
    code, out = run_renames(tmp_path / "old", [row(X)], [row(Y, replaced=REPLACED)], [("test_y", PASS)])
    assert code == 1, out
    red(out, "no result in this candidate for %s, the heir of %s" % (Y, X))


def test_a_renames_with_a_row_that_renames_nothing_does_not_touch_the_others(tmp_path):
    new_row = row(W)  # a row of the branch that no row of main is renamed to
    code, out = run_renames(tmp_path, [row(X)], [row(X), new_row], [("test_y", PASS)])
    assert code == 0 and "OK ci_regressions candidate: 1 regression test(s) passed for linux" in out, out
    code, out = run_renames(tmp_path / "red", [row(X)], [row(X), new_row], [("test_new_on_the_branch", PASS)])
    assert code == 1, out
    lines = red(out, "no result in this candidate")
    assert len(lines) == 1 and lines[0].startswith("FAIL %s (os linux)" % X), out
    code, out = run_renames(tmp_path / "plain", [row(X)], None, [("test_y", PASS)], extra=[])
    assert code == 0, out


def test_renames_names_a_registry_of_main_and_a_branch_registry_that_can_be_read(tmp_path):
    code, out = run_renames(tmp_path, [row(X)], [row(Y, replaced=REPLACED)], [("test_renamed", PASS)],
                            extra=["--renames", "%s=%s" % (tmp_path / "other.json", tmp_path / "branch.json")])
    assert code == 2 and "OK ci_regressions" not in out, out
    # a branch registry that is missing is red: it is never read as "no rename"
    code, out = run_renames(tmp_path / "missing", [row(X)], None, [("test_y", PASS)],
                            extra=["--renames", "%s=%s" % (tmp_path / "missing" / "main.json", tmp_path / "missing" / "nothing.json")])
    assert code == 1 and "OK ci_regressions" not in out, out
    red(out, "branch registry")


# -------------------------------------------------------------------- a rule that was wrong is overturned (replaced.overturned)

GONE = "tests/test_x.py::test_gone"
FIX2 = "oss-invisible/core@" + "b" * 40
OVERTURNED = {"old": GONE, "why": "the rule is the opposite now", "pr": "oss-invisible/core#30",
              "overturned": "the old rule let the lab excuse a name that the browser never sends"}


def _checkout_of(folder, repo):
    """`folder` as CI holds a registry: a git checkout whose `origin` is the GitHub repository `repo`."""
    import subprocess
    subprocess.run(["git", "-C", str(folder), "init", "-q"], check=True, capture_output=True)
    # Written into the config as text: the address is data the registry reads back, and no command is given a real host.
    with open(folder / ".git" / "config", "a", encoding="utf-8") as config:
        config.write('[remote "origin"]\n\turl = https://github.com/%s\n' % repo)


@pytest.fixture
def home(tree):
    """`tree` as a checkout of oss-invisible/core, the repository of its registry."""
    _checkout_of(tree, "oss-invisible/core")
    return tree


def heir(test=X, **kw):
    """The heir of row(GONE) that overturns it: another test, another defect, the fix of the correction."""
    return row(test, **{"defect": "the rule excused a name", "fix": FIX2, "replaced": OVERTURNED, **kw})


def test_an_overturned_rule_changes_its_defect_and_its_fix(home, capsys):
    code, out = run_check(home, capsys, [heir()], main=[row(GONE)])
    assert code == 0, out


def test_without_overturned_a_replaced_row_keeps_its_defect_and_its_fix(home, capsys):
    plain = {k: v for k, v in OVERTURNED.items() if k != "overturned"}
    code, out = run_check(home, capsys, [heir(replaced=plain)], main=[row(GONE)])
    assert code == 1
    red(out, "also changed defect, fix", "replaced.overturned")


@pytest.mark.parametrize("value", ["", "   ", "two\nlines", "two\rlines", 7, None])
def test_overturned_is_one_line_that_says_why(home, capsys, value):
    code, out = run_check(home, capsys, [heir(replaced=dict(OVERTURNED, overturned=value))], main=[row(GONE)])
    assert code == 1
    red(out, "replaced.overturned is empty or not one line")


@pytest.mark.parametrize("fix", [FIX, "OSS-Invisible/Core@" + "a" * 40], ids=["the-same", "another-spelling-of-the-repository"])
def test_an_overturned_rule_names_another_fix(home, capsys, fix):
    code, out = run_check(home, capsys, [heir(fix=fix)], main=[row(GONE)])
    assert code == 1
    red(out, "overturns %s with the same fix" % GONE)


@pytest.mark.parametrize("change, named", [
    ({"os": ["linux"], "why_os": "needs a shell"}, "also changed os, why_os"),
    ({"pr": "oss-invisible/core#30"}, "also changed pr"),
    ({"added": "2026-12-28"}, "also changed added"),
], ids=["a-narrower-os", "another-pr", "another-day"])
def test_an_overturned_rule_changes_nothing_but_defect_and_fix(home, capsys, change, named):
    code, out = run_check(home, capsys, [heir(**change)], main=[row(GONE)])
    assert code == 1
    red(out, named)


def test_the_heir_of_an_overturned_rule_is_a_new_row_for_its_proof(home, capsys):
    """The red run that the old row holds as history proved the old rule: the heir carries none."""
    history = {"red_on_old": "oss-invisible/core/actions/runs/1", "red_kind": "test-on-base"}
    code, out = run_check(home, capsys, [heir()], main=[row(GONE, **history)])
    assert code == 0, out
    code, out = run_check(home, capsys, [heir(**history)], main=[row(GONE, **history)])
    assert code == 1
    red(out, "a new row carries red_on_old and red_kind")


@pytest.mark.parametrize("old_run, new_run", [("pending", "oss-invisible/core/actions/runs/2"), ("oss-invisible/core/actions/runs/1", "pending")],
                         ids=["the-old-row-is-pending", "the-heir-is-pending"])
def test_a_pending_row_is_not_overturned(home, capsys, old_run, new_run):
    old = row("gtest:Toy.Old", red_on_old=old_run, red_kind="test-on-base")
    new = heir("gtest:Toy.New", red_on_old=new_run, red_kind="test-on-base", replaced=dict(OVERTURNED, old="gtest:Toy.Old"))
    code, out = run_check(home, capsys, [new], main=[old])
    assert code == 1
    red(out, "a pending row is not overturned")


@pytest.mark.parametrize("second", ["overturned", "plain"])
def test_an_overturned_rule_has_one_heir(home, capsys, second):
    says = OVERTURNED if second == "overturned" else {k: v for k, v in OVERTURNED.items() if k != "overturned"}
    other = heir(P, replaced=says) if second == "overturned" else row(P, replaced=says)
    for rows in ([heir(), other], [other, heir()]):
        code, out = run_check(home, capsys, rows, main=[row(GONE)])
        assert code == 1, out
        red(out, "two rows replace %s and one overturns it" % GONE)


def test_the_heir_does_not_take_the_name_of_another_row(home, capsys):
    code, out = run_check(home, capsys, [heir(), row(X)], main=[row(GONE), row(X)])
    assert code == 1
    red(out, "appears twice")


@pytest.mark.parametrize("case", ["the-row-is-still-there", "main-has-no-such-row"])
def test_overturned_on_a_row_that_overturns_nothing_is_red(home, capsys, case):
    says = dict(OVERTURNED, old=P if case == "the-row-is-still-there" else GONE)
    rows = [row(P), heir(replaced=says)]
    code, out = run_check(home, capsys, rows, main=[row(P)])
    assert code == 1
    red(out, "it says it overturns %s, and it replaces no row of main" % says["old"])


def test_a_rule_is_not_overturned_in_its_own_place(home, capsys):
    code, out = run_check(home, capsys, [heir(replaced=dict(OVERTURNED, old=X))], main=[row(X)])
    assert code == 1
    red(out, "a row of main changed")


def test_an_overturned_row_already_on_main_stays_green(home, capsys):
    code, out = run_check(home, capsys, [heir()], main=[heir()])
    assert code == 0, out


def test_a_candidate_judges_an_overturned_row_by_its_heir(tmp_path):
    overturned = row(Y, defect="the opposite", fix=FIX2, replaced=dict(REPLACED, overturned="the rule was wrong"))
    code, out = run_renames(tmp_path, [row(X)], [overturned], [("test_renamed", PASS)], origin="oss-invisible/core")
    assert code == 0 and "%s: judged by its heir %s" % (X, Y) in out, out
    code, out = run_renames(tmp_path / "failed", [row(X)], [overturned], [("test_renamed", FAIL)], origin="oss-invisible/core")
    assert code == 1 and "the result of %s, the heir of %s" % (Y, X) in out, out
    code, out = run_renames(tmp_path / "same", [row(X)], [dict(overturned, fix=FIX)], [("test_renamed", PASS)], origin="oss-invisible/core")
    assert code == 1 and "overturns %s with the same fix" % X in out, out
    other = row(W, defect="the opposite", fix=FIX2, replaced=overturned["replaced"])
    code, out = run_renames(tmp_path / "two", [row(X)], [overturned, other], [("test_renamed", PASS)], origin="oss-invisible/core")
    assert code == 1 and "two rows replace %s and one overturns it" % X in out, out


ELSEWHERE = "oss-invisible/engine@" + "c" * 40


@pytest.mark.parametrize("repo, fix, said", [
    ("oss-invisible/core", ELSEWHERE, "its fix is a commit of oss-invisible/engine, not of oss-invisible/core"),
    (None, FIX2, "the repository of the registry is not known"),
], ids=["a-fix-of-another-repository", "no-origin"])
def test_the_fix_of_an_overturned_rule_is_in_the_repository_of_the_registry(tree, tmp_path, capsys, repo, fix, said):
    """`check` and `candidate` refuse it, not only `prove`: the row of a registry of main is judged by what these two say."""
    if repo:
        _checkout_of(tree, repo)
    code, out = run_check(tree, capsys, [heir(fix=fix)], main=[row(GONE)])
    assert code == 1, out
    red(out, said)
    overturned = row(Y, defect="the opposite", fix=fix, replaced=dict(REPLACED, overturned="the rule was wrong"))
    code, out = run_renames(tmp_path / "candidate", [row(X)], [overturned], [("test_renamed", PASS)], origin=repo)
    assert code == 1 and "that replaces it is refused" in out and said in out, out


def test_the_repository_of_the_registry_is_its_origin_and_not_the_one_of_the_old_fix(home, capsys):
    """A registry holds rows that an older repository fixed; the correction of a wrong one is a commit of the repository of today."""
    code, out = run_check(home, capsys, [heir()], main=[row(GONE, fix=ELSEWHERE)])
    assert code == 0, out


@pytest.mark.parametrize("test, extra", [
    ("gtest:Toy.New", {"red_kind": "test-on-base"}),
    ("xpcshell:toolkit/x/test_new.js", {"red_kind": "test-on-base"}),
    ("compile:-Werror:New", {"red_kind": "compile-on-base", "error": "x.cpp(1): error C1: x", "why": "a flag"}),
], ids=["gtest", "xpcshell", "compile"])
def test_the_heir_does_not_hold_the_run_of_the_old_rule(home, capsys, test, extra):
    """The run of the old row was red for the old rule: it proves nothing of the new one."""
    run = "oss-invisible/core/actions/runs/1/job/2"
    old = row(test.replace("ew", "ld"), red_on_old=run, **extra)
    says = dict(OVERTURNED, old=old["test"])
    for again in (run, run.replace("/job/2", "/job/3")):
        code, out = run_check(home, capsys, [heir(test, replaced=says, red_on_old=again, **extra)], main=[old])
        assert code == 1, out
        red(out, "holds the run of the old rule")


# -------------------------------------------------------------------- usage


def test_a_bad_usage_exits_two(capsys):
    for argv in ([], ["check"], ["candidate", "--registry", "r", "--junit-dir", "d", "--os", "macos"],
                 ["candidate", "--registry", "=wrapper/", "--junit-dir", "d", "--os", "linux"], ["nothing"]):
        with pytest.raises(SystemExit) as exc:
            reg.main(argv)
        assert exc.value.code == 2
    capsys.readouterr()


def test_the_real_registry_of_the_repository_is_valid():
    rows, problems = reg.load_registry(str(ROOT / "ci" / "regressions.json"))
    assert rows is not None and problems == []


# -------------------------------------------------------------------- ids


RED_RUN = "oss-invisible/series/actions/runs/123456"


def _ids_registry():
    """pytest rows for linux only, for windows only and for both (one with no os), then one row of every other kind."""
    return [
        row("tests/test_a.py::test_l1", os=["linux"], why_os="the test uses a unix socket"),
        row("tests/test_a.py::test_w1", os=["windows"], why_os="the test reads the registry hive"),
        row("tests/test_a.py::test_b1"),
        row("tests/test_a.py::test_l2", os=["linux"], why_os="the test uses a unix socket"),
        row("tests/test_a.py::test_w2[x-1]", os=["windows"], why_os="the test reads the registry hive"),
        row("tests/test_a.py::test_b2", os=["linux", "windows"]),
        row("tree:tests/test_t.py::test_t", ),
        row("gtest:Suite.Name", red_on_old=RED_RUN, red_kind="test-on-base"),
        row("xpcshell:dom/tests/unit/test_x.js", red_on_old=RED_RUN, red_kind="test-on-base"),
        row("compile:thread-safety-analysis:Thing", red_on_old=RED_RUN + "/job/9", red_kind="compile-on-base", error="error: a thing"),
    ]


def run_ids(tmp_path, capsys, rows, os):
    code = reg.main(["ids", "--registry", _write(tmp_path / "rows.json", rows), "--os", os])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_ids_prints_the_pytest_rows_of_the_system_in_the_order_of_the_registry(tmp_path, capsys):
    rows = _ids_registry()
    code, out, err = run_ids(tmp_path, capsys, rows, "windows")
    assert code == 0 and err == "", err
    assert out.splitlines() == ["tests/test_a.py::test_w1", "tests/test_a.py::test_b1", "tests/test_a.py::test_w2[x-1]",
                                "tests/test_a.py::test_b2"]
    code, out, err = run_ids(tmp_path, capsys, rows, "linux")
    assert code == 0 and err == "", err
    assert out.splitlines() == ["tests/test_a.py::test_l1", "tests/test_a.py::test_b1", "tests/test_a.py::test_l2",
                                "tests/test_a.py::test_b2"]


def test_ids_counts_a_row_without_os_for_both_systems(tmp_path, capsys):
    rows = [row("tests/test_a.py::test_b1")]
    assert "os" not in rows[0]
    for os in ("linux", "windows"):
        code, out, err = run_ids(tmp_path, capsys, rows, os)
        assert (code, out, err) == (0, "tests/test_a.py::test_b1\n", "")


def test_ids_with_no_pytest_row_prints_nothing_says_so_on_stderr_and_exits_zero(tmp_path, capsys):
    rows = [row("tests/test_a.py::test_l1", os=["linux"], why_os="the test uses a unix socket"), row("gtest:Suite.Name", red_on_old=RED_RUN, red_kind="test-on-base")]
    code, out, err = run_ids(tmp_path, capsys, rows, "windows")
    assert (code, out, err) == (0, "", "0 pytest rows for windows\n")
    code, out, err = run_ids(tmp_path, capsys, [], "linux")
    assert (code, out, err) == (0, "", "0 pytest rows for linux\n")


def test_ids_of_a_registry_that_fails_its_schema_is_an_error_and_never_an_empty_list(tmp_path, capsys):
    bad_rows = [row("tests/test_a.py::test_b1"), row("tests/test_a.py::test_b2", added="yesterday")]
    code, out, err = run_ids(tmp_path, capsys, bad_rows, "linux")
    assert code == 2 and out == "" and "FAIL " in err and "test_b2" in err, (code, out, err)
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    code = reg.main(["ids", "--registry", str(tmp_path / "broken.json"), "--os", "linux"])
    captured = capsys.readouterr()
    assert code == 2 and captured.out == "" and "FAIL " in captured.err
    code = reg.main(["ids", "--registry", str(tmp_path / "missing.json"), "--os", "windows"])
    assert code == 2 and capsys.readouterr().out == ""


def test_ids_takes_only_a_known_system_and_kind(capsys):
    for argv in (["ids", "--registry", "r"], ["ids", "--registry", "r", "--os", "macos"],
                 ["ids", "--registry", "r", "--os", "linux", "--kind", "gtest"]):
        with pytest.raises(SystemExit) as exc:
            reg.main(argv)
        assert exc.value.code == 2
    capsys.readouterr()


# -------------------------------------------------------------------- the workflow


def _short_job():
    text = (WORKFLOW.parent / "short.yml").read_text(encoding="utf-8")
    return text[text.index("\n  short:\n"):]


def test_the_required_tests_job_runs_the_registry_check_from_main_on_linux_only():
    job = _short_job()
    assert "runs-on: ubuntu-latest" in job and "matrix" not in job, "the check must run once, on Linux"
    assert "name: regression registry (ci-14)" in job
    step = job[job.index("name: regression registry (ci-14)"):]
    step = step[:step.index("\n      # ")]  # up to the comment of the next step
    assert "if:" not in step, "the check runs in every round"
    assert 'git show "origin/main:scripts/$f"' in step and "git show origin/main:ci/regressions.json" in step
    assert "for f in ci_regressions.py ci_skips.py" in step, "the checker imports ci_skips from its own folder: both are read from main"
    assert "ci_regressions.py\" check" in step and "--registry ci/regressions.json" in step and "--main-registry" in step
    assert "--suites" not in step, "the core has no suite registry file"
    assert "falling back" not in step and "cp scripts/" not in step, "the judge is main's: no copy of the branch's checker"
    assert not (ROOT / "ci" / "required-suites.json").exists()
    assert "needs.short.result" in WORKFLOW.read_text(encoding="utf-8").split("\n  gate:\n", 1)[1], "the short check is part of the verdict"


# -------------------------------------------------------------------- candidate --due-in (a row is due only if the run contains its fix)

import os as _os
import subprocess as _subprocess


def _git(cwd, *args):
    env = {**_os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}
    return _subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def _commit(repo, name):
    (Path(repo) / name).write_text(name, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path):
    """A repository with c1 <- c2 <- c3 on main, and `side` (c1 <- c4) that main does not contain; HEAD at c3."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    c = {"c1": _commit(repo, "one"), "c2": _commit(repo, "two"), "c3": _commit(repo, "three")}
    _git(repo, "checkout", "-q", "-b", "side", c["c1"])
    c["c4"] = _commit(repo, "four")
    _git(repo, "checkout", "-q", "main")
    return repo, c


def _due_row(sha, test=X, repo="oss-invisible/core"):
    return row(test, fix="%s@%s" % (repo, sha))


def _due_run(tmp_path, capsys, rows, due, *, results=True):
    if results:
        _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_y", PASS)])
    else:
        _junit(tmp_path / "junit" / "a.xml", [("tests.test_x", "test_other", PASS)])
    extra = []
    for name, gitdir in due:
        extra += ["--due-in", "%s=%s" % (name, gitdir)]
    return run_candidate(tmp_path, capsys, rows, extra=extra)


def test_a_due_row_with_its_result_passed_is_green(tmp_path, capsys, history):
    repo, c = history
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c2"])], [("oss-invisible/core", repo)])
    assert code == 0 and "1 regression test(s) passed" in out and "0 not due" in out and "not due in this run:" not in out.split("OK")[0], out


def test_a_row_whose_fix_is_the_head_is_due(tmp_path, capsys, history):
    repo, c = history
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c3"])], [("oss-invisible/core", repo)], results=False)
    assert code == 1
    red(out, "no result in this candidate")


def test_a_due_row_with_no_result_is_red(tmp_path, capsys, history):
    repo, c = history
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c1"])], [("oss-invisible/core", repo)], results=False)
    assert code == 1
    red(out, "no result in this candidate")


def test_a_row_that_is_not_due_is_listed_by_name_is_not_red_and_is_not_counted_as_passed(tmp_path, capsys, history):
    repo, c = history
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c4"])], [("oss-invisible/core", repo)], results=False)
    assert code == 0, out   # a run that does not contain the fix owes no result for it
    assert ("%s: not due in this run: oss-invisible/core at %s does not contain the fix %s" % (X, c["c3"][:12], c["c4"][:12])) in out
    assert "0 regression test(s) passed" in out and "1 not due" in out
    # not counted as passed: with a result it is still 0 passed, and the same row once the run does contain the fix owes its result and is red
    code, out = _due_run(tmp_path / "w", capsys, [_due_row(c["c4"])], [("oss-invisible/core", repo)], results=True)
    assert code == 0 and "0 regression test(s) passed" in out, out
    _git(repo, "checkout", "-q", "side")
    code, out = _due_run(tmp_path / "x", capsys, [_due_row(c["c4"])], [("oss-invisible/core", repo)], results=False)
    assert code == 1 and "not due in this run" not in out, out
    red(out, "no result in this candidate")


def test_a_fix_that_does_not_exist_is_red_and_never_not_due(tmp_path, capsys, history):
    repo, _ = history
    code, out = _due_run(tmp_path, capsys, [_due_row("e" * 40)], [("oss-invisible/core", repo)])
    assert code == 1 and "not due in this run" not in out, out
    red(out, "does not exist")


def test_a_row_whose_repository_has_no_due_in_is_red(tmp_path, capsys, history):
    repo, c = history
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c1"], repo="oss-invisible/playwright")], [("oss-invisible/core", repo)])
    assert code == 1 and "not due in this run" not in out, out
    red(out, "no --due-in for oss-invisible/playwright")


def test_a_gitdir_that_is_not_a_git_repository_is_red(tmp_path, capsys, history):
    _, c = history
    plain = tmp_path / "plain"
    plain.mkdir()
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c1"])], [("oss-invisible/core", plain)])
    assert code == 1
    red(out, "not a git repository")


def test_a_shallow_clone_that_cannot_decide_is_red(tmp_path, capsys, history):
    repo, c = history
    shallow = tmp_path / "shallow"
    _subprocess.run(["git", "clone", "-q", "--depth", "1", "--no-local", repo.as_uri(), str(shallow)], check=True, capture_output=True)
    assert _git(shallow, "rev-parse", "--is-shallow-repository") == "true"
    code, out = _due_run(tmp_path, capsys, [_due_row(c["c1"])], [("oss-invisible/core", shallow)])   # c1 is past the cut
    assert code == 1 and "not due in this run" not in out, out
    red(out, "shallow")
    # what a shallow clone does hold is decided: the fix is its HEAD
    code, out = _due_run(tmp_path / "ok", capsys, [_due_row(c["c3"])], [("oss-invisible/core", shallow)])
    assert code == 0 and "1 regression test(s) passed" in out, out


def test_a_malformed_or_repeated_due_in_is_a_usage_error(tmp_path, history):
    repo, _ = history
    base = ["candidate", "--registry", _write(tmp_path / "rows.json", [row(X)]), "--junit-dir", str(tmp_path / "j"), "--os", "linux"]
    for bad in (["--due-in", "oss-invisible/core"], ["--due-in", "core=" + str(repo)],
                ["--due-in", "a/b=" + str(repo), "--due-in", "a/b=" + str(repo)]):
        with pytest.raises(SystemExit) as exc:
            reg.main(base + bad)
        assert exc.value.code == 2


def test_without_due_in_every_row_is_due_as_before(tmp_path, capsys, history):
    _, c = history
    code, out = run_candidate(tmp_path, capsys, [_due_row("e" * 40)], extra=())
    assert code == 1
    red(out, "no result in this candidate")
    assert "not due" not in out


def test_no_test_of_the_registry_imports_through_the_tests_package():
    """The gate of the engine runs these files from another root (`-c core/pyproject.toml`), where `tests` is not a package: one such
    import stops the collection of every one of them (gate of the 78, sixth reading)."""
    root = Path(__file__).resolve().parents[1]
    rows = json.loads((root / "ci" / "regressions.json").read_text(encoding="utf-8"))
    files = {root / row["test"].split("::")[0] for row in rows} | set((root / "tests").glob("_*.py"))
    through = re.compile(r"^[ \t]*(?:from tests[. ]|import tests\b)", re.MULTILINE)
    assert [f.name for f in sorted(files) if f.is_file() and through.search(f.read_text(encoding="utf-8"))] == []


def test_a_line_the_console_has_no_byte_for_is_printed_escaped_and_the_rows_stay_proved(monkeypatch):
    """A line of the checker carries what a test printed, and the console of a Windows runner is cp1252: a character it
    has no byte for ended the proof of the rows in a traceback, with every row proved."""
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr(reg, "prove", lambda *args: (["OK %s: it fails on the parent (as required): \ufffd" % X], []))
    assert reg.main(["prove", "--registry", "r.json", "--repo", "oss-invisible/core"]) == 0
    console.flush()
    assert b"\\ufffd" in console.buffer.getvalue()


# -------------------------------------------------------------------- the public names


#: What other repositories call: the name, and its parameters, "=" on those a caller may leave out.
PUBLIC = {
    "load_registry": ("path", "label="),
    "new_rows": ("rows", "main_registry"),
    "_valid_heir": ("old", "branch_rows", "repo="),
}


def test_the_names_other_repositories_call_keep_their_signature():
    """PUBLIC is what other repositories call after reading scripts/ci_regressions.py from the main of this one. A change reaches them the
    day it is merged, and no round of theirs runs before: a name goes away, or a parameter becomes required, only after its callers stopped
    using it. The callers, found by grep on the main of every repository that reads the script:
    - .github/workflows/gate.yml of firefox_antidetect_patch, its copy under platform/ci/src, and the same two files of the series:
      load_registry(path, label) and _valid_heir(old, rows);
    - scripts/ci_regressions_prove.py of playwright: load_registry(path), new_rows(rows, main_registry) and PROVE_TIMEOUT.
    playwright_mcp runs it as a command line only; selenium and puppeteer do not read it."""
    for name, expected in PUBLIC.items():
        found = tuple(p.name + ("" if p.default is p.empty else "=") for p in inspect.signature(getattr(reg, name)).parameters.values())
        assert found == expected, "%s is called from other repositories as %s" % (name, expected)
    assert reg.PROVE_TIMEOUT > 0


def test_the_heir_read_with_two_arguments_says_what_it_did_not_check(capsys):
    old, new = row(GONE), heir()
    got, note = reg._valid_heir(old, [new])
    assert got == new and "NOT checked here" in note and X in note
    said = capsys.readouterr()
    assert "NOT checked here" in said.err and said.out == ""  # the caller writes its list of ids to stdout
    plain = row(P, replaced={k: v for k, v in OVERTURNED.items() if k != "overturned"})
    assert reg._valid_heir(old, [plain]) == (plain, None)
    assert capsys.readouterr().err == ""
    got, why = reg._valid_heir(old, [heir(fix=FIX)])
    assert got is None and "with the same fix" in why


@pytest.mark.parametrize("repo, told", [(None, "is not known"), ("oss-invisible/engine", "not of oss-invisible/engine")], ids=["unknown", "another"])
def test_the_heir_read_with_a_repository_is_held_to_it(repo, told):
    old, new = row(GONE), heir()
    assert reg._valid_heir(old, [new], "oss-invisible/core") == (new, None)
    got, why = reg._valid_heir(old, [new], repo)
    assert got is None and told in why
