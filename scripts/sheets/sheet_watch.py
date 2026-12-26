#!/usr/bin/env python3
"""Watches the pull requests of the series, the core and the wrapper for their questions sheet.

  python -I sheet_watch.py [--state PATH]

For every open PR that is not a draft, and every PR merged since the first run, it runs the check of
sheet_gate.py (sheet present, every row the skeleton asks, no empty or "not yet proven" answer)
and prints only what changed since the last run: a new PR, a new head, a verdict that changed, a
merge. The state (what was already reported) is a JSON file, by default the one named in the local
configuration (see tools_config.py), under the coordination folder. Prints a fixed line when nothing
changed.

Python 3 stdlib only, plus `gh`.
"""
import datetime
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tools_config  # noqa: E402
import sheet_gate as gate  # noqa: E402

CFG = tools_config.section("sheet_watch")
MSG = CFG["messages"]
WORDS = CFG["words"]
STATE = os.path.join(gate.COORD, *CFG["paths_extra"]["state_rel"].split("/"))
VERDICT_OK = WORDS["verdict_ok"]
VERDICT_BLOCKED = WORDS["verdict_blocked"]
ELLIPSIS = " " + chr(0x2026)


def gh_json(args):
    out = subprocess.run(["gh"] + args, capture_output=True, text=True, encoding="utf-8", timeout=90)
    if out.returncode != 0:
        raise RuntimeError("gh %s: %s" % (" ".join(args), out.stderr.strip()))
    return json.loads(out.stdout or "[]")


def list_prs(key, since):
    repo = gate.REPOS[key]
    open_prs = gh_json(["pr", "list", "-R", repo, "--state", "open", "--limit", "100",
                        "--json", "number,headRefOid,isDraft,title"])
    merged = gh_json(["pr", "list", "-R", repo, "--state", "merged", "--limit", "100",
                      "--search", "merged:>=%s" % since,
                      "--json", "number,headRefOid,mergedAt,title"])
    return ([p for p in open_prs if not p.get("isDraft")], merged)


def verdict(key, num, check=None):
    reasons = (check or gate.check)(key, num)
    return (VERDICT_OK if not reasons else VERDICT_BLOCKED), reasons


RULE_FILES = [CFG["paths"]["project_rules"], CFG["paths"]["workflow_doc"],
              CFG["paths"]["test_rules"], CFG["paths"]["global_rules"]]
RULE_FILES += glob.glob(os.path.join(CFG["paths"]["skills_dir"], "*", "SKILL.md"))


def only_changed_after(reasons, merged_at, rule_mtimes=None):
    """True when every reason is a question whose text changed, and a local rule file changed after
    the merge: the sheet answered the questions of its time. A rule of a repo's main (the series,
    the core, the wrapper) that changed after the merge is not seen here, and stays a report."""
    if not merged_at or not reasons:
        return False
    tags = []
    for r in reasons:
        if WORDS["missing_or_changed_marker"] not in r:
            return False
        tags += [t.strip() for t in r.rsplit(": ", 1)[-1].replace(ELLIPSIS, "").split(", ")]
    if not tags or not all(t.endswith("(%s)" % WORDS["changed_suffix"]) for t in tags):
        return False
    try:
        merged = datetime.datetime.strptime(merged_at, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return False
    mtimes = rule_mtimes if rule_mtimes is not None else [
        os.path.getmtime(f) for f in RULE_FILES if os.path.exists(f)]
    return any(m > merged for m in mtimes)


def step(state, prs_by_key, check=None):
    """New report lines, and the state updated in place. prs_by_key: key -> (open, merged)."""
    seen = state.setdefault("seen", {})
    lines = []
    for key, (open_prs, merged) in prs_by_key.items():
        for p in merged:
            k = "%s#%d" % (key, p["number"])
            if seen.get(k, {}).get("merged"):
                continue
            v, reasons = verdict(key, p["number"], check)
            seen[k] = {"head": p.get("headRefOid", ""), "verdict": v, "merged": True}
            if v != VERDICT_OK and only_changed_after(reasons, p.get("mergedAt", "")):
                lines.append(MSG["merged_changed_after"] % (gate.REPOS[key], p["number"]))
            elif v != VERDICT_OK:
                lines.append(MSG["merged_incomplete"]
                             % (p.get("mergedAt", ""), gate.REPOS[key], p["number"],
                                p.get("title", ""), reasons[0]))
            else:
                lines.append(MSG["merged_complete"] % (gate.REPOS[key], p["number"]))
        for p in open_prs:
            k = "%s#%d" % (key, p["number"])
            head = p.get("headRefOid", "")
            v, reasons = verdict(key, p["number"], check)
            old = seen.get(k)
            seen[k] = {"head": head, "verdict": v, "merged": False}
            if old and old.get("head") == head and old.get("verdict") == v:
                continue
            if v == VERDICT_OK:
                lines.append(MSG["open_ready"] % (gate.REPOS[key], p["number"], p.get("title", "")))
            else:
                lines.append(MSG["open_incomplete"]
                             % (gate.REPOS[key], p["number"], p.get("title", ""), head[:12],
                                " | ".join(reasons)))
    return lines


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    path = STATE
    if len(argv) == 3 and argv[1] == "--state":
        path = argv[2]
    state = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    if "since" not in state:
        state["since"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        prs = {key: list_prs(key, state["since"]) for key in gate.REPOS}
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        print(MSG["check_failed"] % e)
        return 1
    lines = step(state, prs)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(state, f, indent=1, sort_keys=True)
    print("\n".join(lines) if lines else MSG["nothing_new"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
