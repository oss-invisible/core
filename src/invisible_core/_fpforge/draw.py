"""The one way the generator reads a seed (#419).

A seed is an int in 0 .. 2**31 - 1: `check_seed` refuses anything else where the seed enters.
`draw(seed, field, option)` is BLAKE2b over the JSON text of the three, cut to 64 bits. It has no
state, so no draw has a position and no field can move another.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

#: The largest seed: a seed is declared to the engine as an int pref, and an int pref is an int32.
SEED_MAX = 2**31 - 1


def check_seed(seed: Any) -> int:
    """`seed` when it is an int in 0 .. SEED_MAX. A bool, a float, a str or any other value is a ValueError."""
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= SEED_MAX:
        raise ValueError(f"a seed is an int in 0 .. {SEED_MAX}, not {seed!r}")
    return int(seed)


_JSON = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def text(value: Any) -> str:
    """The JSON text that tells a value apart from every other: 1, 1.0, true and "1" are four."""
    return _JSON.encode(value)


def field_text(field: Any) -> str:
    """The JSON text of a field's name, a non-empty str."""
    if not isinstance(field, str) or not field:
        raise ValueError(f"a field is a non-empty str, not {field!r}")
    return text(field)


def draw_of(seed: int, field_text: str, option_text: str) -> int:
    """`draw` for a seed already checked and the JSON texts of its field and of its option."""
    data = f"[{seed},{field_text},{option_text}]".encode("ascii")
    return int.from_bytes(hashlib.blake2b(data, digest_size=8).digest(), "big")


def draw(seed: int, field: str, option: Any = None) -> int:
    """A 64-bit integer that depends on `seed`, `field` and `option`, and on nothing else.

    BLAKE2b reads the JSON text of [seed, field, option], so two different triples never give it the
    same input.
    """
    return draw_of(check_seed(seed), field_text(field), text(option))
