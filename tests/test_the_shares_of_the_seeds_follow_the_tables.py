"""The share of the seeds that get an option is the share its table gives it (#419).

Over 12,000 seeds, for every draw of the profile and every row of its table that seeds reach: the share of the seeds
of the row that get an option is within five standard errors of that option's share of the row's weights, the
standard error being sqrt(w (1 - w) / n) for a share w over the n seeds of the row. An option of a table of kind
"each" is let in with its own probability, held the same way. No seed gets a value its row does not list, and none
gets an option of weight 0.

Known-bad: a pick that reads the weights of another row; a field that reads a table through other parents than the
ones it declares; a weight read as a probability, or the reverse; a table changed without its seeds moving. The
control swaps two weights of the thread table, in the row of one processor family, and the shares of today's seeds no longer fit it.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, is_dataclass, replace
from fractions import Fraction

import pytest

from invisible_core._fpforge.draw import text
from invisible_core._fpforge.generate import REGISTRY, TABLES, compute
from invisible_core._fpforge.pick import option

SEEDS = range(12_000)
STANDARD_ERRORS = 5


def _draws():
    """The drawn fields of the profile: a record is one of them."""
    return sorted((f for f in REGISTRY.fields if f.declared.kind == "drawn"), key=lambda f: f.key)


@pytest.fixture(scope="module")
def machines():
    return [compute(REGISTRY, TABLES, seed) for seed in SEEDS]


def off(machines, f, table):
    """The (row, option, share of the seeds, share of the table) that do not fit, and the values no row lists."""
    reached, taken, strangers = Counter(), Counter(), []
    for machine in machines:
        row = tuple(text(machine[p]) for p in f.declared.parents)
        reached[row] += 1
        values = machine[f.key] if table.kind == "each" else [machine[f.key]]
        values = [asdict(value) if is_dataclass(value) else value for value in values]
        for value in values:
            at = next((i for i, o in enumerate(table.options[row]) if o.value == value), None)
            if at is None:
                strangers.append((row, value))
            taken[row, at] += 1
    wrong = []
    for row, n in sorted(reached.items()):
        options = table.options[row]
        total = sum(Fraction(o.p, o.q) for o in options) if table.kind == "one" else 1
        for at, o in enumerate(options):
            share, got = float(Fraction(o.p, o.q) / total), taken[row, at] / n
            allowed = STANDARD_ERRORS * math.sqrt(share * (1 - share) / n) + 1 / n if share else 0
            if abs(got - share) > allowed:
                wrong.append((row, o.value, round(got, 4), round(share, 4), n))
    return wrong, strangers


@pytest.mark.parametrize("f", _draws(), ids=[f.key for f in _draws()])
def test_the_seeds_of_a_row_get_its_options_by_their_weights(machines, f):
    wrong, strangers = off(machines, f, TABLES[f.declared.table])
    assert not strangers, strangers[:3]
    assert not wrong, wrong[:5]


def test_every_table_is_reached_and_every_draw_is_held():
    assert {f.declared.table for f in _draws()} == set(TABLES)
    assert len(_draws()) >= 7


def test_a_table_that_is_not_the_one_the_seeds_were_drawn_from_does_not_fit(machines):
    """The control: in the row of one processor family, the weights of 4 and of 8 threads change places."""
    threads_field = REGISTRY.field("hardware.concurrency")
    threads = TABLES["threads"]
    row = (text("gen9-coffeelake-gt2"),)
    weight = {o.value: o.weight for o in threads.options[row]}
    assert weight[4] != weight[8]
    swapped = tuple(option(o.value, weight[{4: 8, 8: 4}.get(o.value, o.value)]) for o in threads.options[row])
    wrong, strangers = off(machines, threads_field, replace(threads, options={**threads.options, row: swapped}))
    assert not strangers and {(r, value) for r, value, *_ in wrong} == {(row, 4), (row, 8)}
