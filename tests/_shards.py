"""The unit suite runs in parts (ci.yml: `tests` and the two jobs of the default selection): which tests each part runs.

A test file goes to one part, whole, and the files take the parts in turn in the order of their names. The exceptions are the files
whose tests are most of the time of one worker (``SPLIT_BY_TEST``): their tests take the parts in turn. Together the parts run every
test once, whatever their number; tests/test_the_default_selection_of_windows_runs_on_two_runners.py holds it.
"""
from __future__ import annotations

SPLIT_BY_TEST = frozenset({
    "tests/test_every_rule_holds_on_every_combination.py",
    "tests/test_every_value_of_a_seed_is_held.py",
    "tests/test_no_seed_gives_an_impossible_value.py",
    "tests/test_the_machine_digest.py",
})


def parse(shard: str) -> "tuple[int, int]":
    """``"1/2"`` -> ``(1, 2)``. Anything else is an error, never a run of some part of the tests by chance."""
    number, _, of = shard.partition("/")
    if not (number.isdigit() and of.isdigit() and 1 <= int(number) <= int(of)):
        raise ValueError("a part of the selection is <number>/<of>, with 1 <= number <= of; got %r" % shard)
    return int(number), int(of)


def mine(nodeids: "list[str]", number: int, of: int) -> "list[bool]":
    """For each of the collected tests, whether part ``number`` of ``of`` runs it. Every part is given the same collected tests."""
    files = sorted({nodeid.split("::", 1)[0] for nodeid in nodeids} - SPLIT_BY_TEST)
    turn = {name: at % of for at, name in enumerate(files)}
    seen: "dict[str, int]" = {}
    kept = []
    for nodeid in nodeids:
        name = nodeid.split("::", 1)[0]
        if name in SPLIT_BY_TEST:
            seen[name] = seen.get(name, -1) + 1
            kept.append(seen[name] % of == number - 1)
        else:
            kept.append(turn[name] == number - 1)
    return kept
