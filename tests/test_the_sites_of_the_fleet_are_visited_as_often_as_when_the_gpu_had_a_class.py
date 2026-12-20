"""Each site of the browsing history is visited by as many seeds of the fleet as it was when the GPU had a class (the 77).

The 76 drew the history for the class `classify_gpu` gave the GPU, and the 77 draws one row, with no parent, because no
public source crosses the sites with the GPU. The probability of each site in that row is the one of main's
cpt_browsing_given_class.json averaged over the classes, each weighing the personas of gpu_personas.json that had it:
the GTX 980 persona was `low_end`, the three others `mid_range` (the classification of the core at b477ad6, whose
function is gone). So the frequency of each site over the fleet, the sum over the personas of their weight times the
probability the site had for their class, is what it was.

The probabilities of main are read from its commit, which a shallow clone does not have: a run of GitHub Actions
checks out the whole history, and there a missing commit is a failure; on a PC the test skips.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
from fractions import Fraction
from decimal import Decimal
from pathlib import Path

import pytest

from invisible_core._fpforge.generate import TABLES

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
#: The class `classify_gpu` of the core at b477ad6 gave each persona of gpu_personas.json.
CLASS_OF_THE_PERSONA = {
    "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0, D3D11)": "low_end",
    "ANGLE (Intel, Intel(R) HD Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)": "mid_range",
    "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)": "mid_range",
    "ANGLE (AMD, Radeon R9 200 Series Direct3D11 vs_5_0 ps_5_0, D3D11)": "mid_range",
}
#: Both are written decimals of the same sums; a float of the table and its fraction differ by the last bit.
TOLERANCE = 1e-12


def _main():
    spec = importlib.util.spec_from_file_location("_tables_of_main_for_the_history",
                                                  ROOT / "scripts" / "tables" / "from_the_tables_of_main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    there = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{module.COMMIT}^{{commit}}"],
                           capture_output=True).returncode == 0
    if not there:
        why = f"commit {module.COMMIT} of main is not in this clone"
        if os.environ.get("GITHUB_ACTIONS") == "true":
            pytest.fail(why)
        pytest.skip(why)
    return module


def test_every_site_is_visited_as_often_in_the_fleet_as_it_was_with_the_class_of_the_gpu():
    """Known-bad: a table whose sites were weighed by the probabilities of one class (mid_range alone), or a mean of the
    six classes of main's table with no weight (four of them had no persona)."""
    main = _main()
    pool, _ = main._read("browsing_pool.json")
    table, _ = main._read("cpt_browsing_given_class.json")
    personas = TABLES["gpu_personas"].rows([])
    total = sum(Fraction(Decimal(repr(o.weight))) for o in personas)
    before = {}
    for o in personas:
        klass = CLASS_OF_THE_PERSONA[o.value["renderer"]]
        share = Fraction(Decimal(repr(o.weight))) / total
        for site in pool["entries"]:
            before[site["name"]] = before.get(site["name"], 0) + share * Fraction(
                Decimal(repr(table["table"][klass].get(site["name"], 0))))
    rows = TABLES["browsing_history"].rows([])
    assert [o.value["name"] for o in rows] == [site["name"] for site in pool["entries"]]
    assert set(CLASS_OF_THE_PERSONA) == {o.value["renderer"] for o in personas}
    for o in rows:
        assert abs(o.p / o.q - float(before[o.value["name"]])) < TOLERANCE, o.value["name"]


def test_the_history_has_one_row_and_no_parent():
    assert TABLES["browsing_history"].parents == ()
    assert list(TABLES["browsing_history"].options) == [()]
