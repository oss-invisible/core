"""One kind of seed, one draw, one pick (#419).

A seed is an int in 0 .. 2**31 - 1, and anything else is refused where the seed enters:
`generate_profile`, `resolve_session_seed` (the seed given and the one a profile records),
`record_session_seed`, and through them `get_default_stealth_prefs`, before the network is asked.
`draw` depends on the seed, the field and the option only. The CI runs this file on Windows and on
Linux, so the digests below hold on both. `pick` moves, on a change of its table, only the seeds
that enter or leave the rows that changed.
"""
from __future__ import annotations

import ast
import json
from collections import Counter
from decimal import ROUND_HALF_EVEN, Context, Decimal
from pathlib import Path

import pytest

from invisible_core import config
from invisible_core._fpforge import _draw
from invisible_core._fpforge._draw import SEED_MAX, _neg_ln_u, check_seed, draw, include, pick
from invisible_core._fpforge.profile import generate_profile
from invisible_core.session_seed import SEED_FILE, record_session_seed, resolve_session_seed

#: The thread table of today's generator, as `_sampler` reads `win_hw_marginals.json`: a real table to change.
THREADS = [(8, .275438), (12, .21895), (4, .160289), (16, .138685), (20, .040314), (2, .025468),
           (24, .023537), (6, .022571), (32, .022209), (14, .015812), (3, .011828), (28, .010621),
           (22, .010381), (5, .008569), (10, .005673), (7, .005552), (9, .004103)]
SEEDS = range(2000)
NOT_SEEDS = [-1, SEED_MAX + 1, 2**32, 2**40, True, False, 42.0, "42"]

#: (seed, field, option, the draw, -ln(u) in units of 2**-96), taken once.
DIGESTS = [
    (0, "gpu", "x", 12476714673306756498, 30980097251721345985412446160),
    (42, "hardware.concurrency", 8, 9109481005935083309, 55901184332340983320624106729),
    (SEED_MAX, "screen", {"w": 1920, "h": 1080, "dpr": 1.25}, 7963579636325310720,
     66552391758643990052304023762),
]
#: seed -> the thread count `pick` gives it from THREADS, taken once.
PICKS = {0: 8, 1: 8, 27: 6, 42: 4, 59: 16, SEED_MAX: 12}


def test_a_seed_is_an_int_from_0_to_2_to_the_31_minus_1():
    for seed in (0, 1, 42, SEED_MAX):
        assert check_seed(seed) == seed
    for seed in NOT_SEEDS + [None]:
        with pytest.raises(ValueError):
            check_seed(seed)


@pytest.mark.parametrize("seed", NOT_SEEDS)
def test_a_seed_out_of_range_is_refused_where_it_enters(seed, tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        generate_profile(seed)
    with pytest.raises(ValueError):
        resolve_session_seed(seed)
    with pytest.raises(ValueError):
        record_session_seed(tmp_path / "profile", seed)
    assert not (tmp_path / "profile").exists()
    monkeypatch.setattr(config, "prepare_session_geo", lambda *a, **k: pytest.fail("the network was asked"))
    with pytest.raises(ValueError):
        config.get_default_stealth_prefs(seed=seed)


def test_a_profile_that_records_a_seed_out_of_range_is_refused(tmp_path):
    (tmp_path / SEED_FILE).write_text(json.dumps({"seed": 2**32}), encoding="utf-8")
    with pytest.raises(ValueError, match="use a new profile directory"):
        resolve_session_seed(None, tmp_path)


def test_a_draw_depends_on_the_seed_the_field_and_the_option_only():
    assert draw(7, "f", 8) == draw(7, "f", 8)
    triples = [(7, "f", 8), (8, "f", 8), (7, "g", 8), (7, "f", 9), (7, "f", "8"), (7, "f", 8.0),
               (7, "f", None), (7, "ab", "c"), (7, "a", "bc"), (7, "f", [8]), (7, "f", {"8": 8})]
    assert len({draw(*t) for t in triples}) == len(triples)
    with pytest.raises(ValueError):
        draw(7, "", 8)
    with pytest.raises(ValueError):
        draw(SEED_MAX + 1, "f", 8)


def test_the_draws_and_the_picks_are_the_same_bits_on_every_system():
    for seed, field, option, d, e in DIGESTS:
        assert draw(seed, field, option) == d
        assert _neg_ln_u(d) == e
    assert {seed: pick(seed, "hardware.concurrency", THREADS) for seed in PICKS} == PICKS


def test_the_integer_logarithm_is_within_2_to_the_minus_90_of_the_exact_one():
    ctx = Context(prec=80, rounding=ROUND_HALF_EVEN)
    unit = Decimal(2**96)
    for d in [0, 1, 2, 3, 127, 128, 2**32, 2**63, 2**64 - 2, 2**64 - 1] + [draw(s, "check") for s in SEEDS]:
        exact = ctx.multiply(ctx.minus(ctx.ln(ctx.divide(Decimal(2 * d + 1), Decimal(2**65)))), unit)
        assert _neg_ln_u(d) > 0
        assert abs(ctx.subtract(Decimal(_neg_ln_u(d)), exact)) < 64


def test_the_draw_module_uses_no_floating_point_logarithm():
    tree = ast.parse(Path(_draw.__file__).read_text(encoding="utf-8"))
    modules = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    modules |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not modules & {"math", "cmath", "numpy"}


def test_the_pick_follows_the_weights():
    table = [("a", 0.5), ("b", 0.3), ("c", 0.2)]
    counts = Counter(pick(seed, "share", table) for seed in range(20000))
    for option, weight in table:
        assert abs(counts[option] / 20000 - weight) < 0.015


def _picks(table):
    return {seed: pick(seed, "hardware.concurrency", table) for seed in SEEDS}


def test_a_change_of_a_table_moves_only_the_seeds_that_enter_or_leave_the_rows_that_changed():
    before = _picks(THREADS)

    after = _picks([(v, w) for v, w in THREADS if v % 2 == 0])
    assert {s for s in SEEDS if after[s] != before[s]} == {s for s in SEEDS if before[s] % 2} != set()

    after = _picks(THREADS + [(18, 0.02)])
    assert {after[s] for s in SEEDS if after[s] != before[s]} == {18}

    after = _picks([(v, 0.2 if v == 8 else w) for v, w in THREADS])
    assert {before[s] for s in SEEDS if after[s] != before[s]} == {8}

    after = _picks([(v, 0.3 if v == 4 else w) for v, w in THREADS])
    assert {after[s] for s in SEEDS if after[s] != before[s]} == {4}

    assert _picks(list(reversed(THREADS))) == before


@pytest.mark.parametrize("table", [[(8, 1), (8, 2)], [(8, 0), (4, 0)], [], [(8, -1)], [(8, float("nan"))],
                                   [(8, float("inf"))], [(8, True)], [(8, "1")]])
def test_a_table_with_an_option_twice_or_without_a_positive_weight_is_refused(table):
    with pytest.raises(ValueError):
        pick(1, "f", table)


def test_options_of_one_weight_are_picked_by_their_draws_alone():
    """Of two options with the same weight the larger u has the larger score, so no logarithm is needed: the option
    with the largest draw wins, every option as often as the others, and a new one takes only the seeds it wins."""
    table = [(v, 1) for v in range(8)]
    picks = {seed: pick(seed, "noise", table) for seed in range(8000)}
    assert all(picks[s] == max(range(8), key=lambda v: draw(s, "noise", v)) for s in range(200))
    counts = Counter(picks.values())
    assert all(abs(counts[v] / 8000 - 1 / 8) < 0.015 for v in range(8))
    after = {seed: pick(seed, "noise", table + [(8, 1)]) for seed in range(8000)}
    assert {after[s] for s in after if after[s] != picks[s]} == {8}


def test_an_option_is_included_with_its_probability_and_by_its_own_draw():
    share = sum(include(seed, "history", "example.org", 0.3) for seed in range(20000)) / 20000
    assert abs(share - 0.3) < 0.015
    assert not any(include(seed, "history", "a", 0) for seed in range(500))
    assert all(include(seed, "history", "a", 1) for seed in range(500))
    lower = {seed for seed in range(5000) if include(seed, "history", "a", 0.3)}
    higher = {seed for seed in range(5000) if include(seed, "history", "a", 0.5)}
    assert lower < higher
    with pytest.raises(ValueError):
        include(1, "history", "a", 1.5)
