"""The one way the generator reads a seed, and the one way it picks a row of a table (#419).

A seed is an int in 0 .. 2**31 - 1: `check_seed` refuses anything else where the seed enters.
`draw(seed, field, option)` is BLAKE2b over the JSON text of the three, cut to 64 bits. It has no
state, so no draw has a position and no field can move another. `pick` is weighted rendezvous
hashing: every option scores weight / -ln(u), with u from its own draw, and the highest score wins.
A change of a table moves only the seeds that enter or leave the rows that changed, and the order of
the rows changes nothing. -ln(u) is computed in integers, so every system gives the same bits:
`math.log` comes from the platform's C library and is not promised to.
"""
from __future__ import annotations

import hashlib
import json
from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Any, Iterable, NamedTuple, Optional, Tuple

#: The largest seed: a seed is declared to the engine as an int pref, and an int pref is an int32.
SEED_MAX = 2**31 - 1

#: -ln(u) is a fixed-point integer in units of 2**-96.
_FRAC = 96


def check_seed(seed: Any) -> int:
    """`seed` when it is an int in 0 .. SEED_MAX. A bool, a float, a str or any other value is a ValueError."""
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= SEED_MAX:
        raise ValueError(f"a seed is an int in 0 .. {SEED_MAX}, not {seed!r}")
    return int(seed)


_JSON = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _field_text(field: Any) -> str:
    if not isinstance(field, str) or not field:
        raise ValueError(f"a field is a non-empty str, not {field!r}")
    return _JSON.encode(field)


def _digest(seed: int, field_text: str, option_text: str) -> int:
    data = f"[{seed},{field_text},{option_text}]".encode("ascii")
    return int.from_bytes(hashlib.blake2b(data, digest_size=8).digest(), "big")


def draw(seed: int, field: str, option: Any = None) -> int:
    """A 64-bit integer that depends on `seed`, `field` and `option`, and on nothing else.

    BLAKE2b reads the JSON text of [seed, field, option], so two different triples never give it the
    same input.
    """
    return _digest(check_seed(seed), _field_text(field), _JSON.encode(option))


def _log_table() -> Tuple[int, Tuple[int, ...]]:
    """ln 2 and ln(1 + j/16) for j in 0..15, in units of 2**-96, from decimal's correctly rounded ln."""
    ctx = Context(prec=40, rounding=ROUND_HALF_EVEN)
    unit = Decimal(1 << _FRAC)
    ln2 = int(ctx.multiply(ctx.ln(Decimal(2)), unit))
    return ln2, tuple(int(ctx.multiply(ctx.ln(ctx.divide(Decimal(16 + j), Decimal(16))), unit)) for j in range(16))


#: Constants of the module, computed when it loads, as a table is read from its file.
_LN2, _LN_TABLE = _log_table()


def _neg_ln_u(d: int) -> int:
    """-ln(u) in units of 2**-96, for u = (2d + 1) / 2**65: the u of the draw d, strictly inside (0, 1).

    n = 2d + 1 is 2**k * m with m in [1, 2), and m = b (1 + r) with b = 1 + j/16 from the table.
    ln(1 + r) is 2 atanh(s), with s = (m - b) / (m + b) below 1/32, summed until its terms are 0.
    """
    n = 2 * d + 1
    k = n.bit_length() - 1
    m = n << (_FRAC - k)
    j = (m >> (_FRAC - 4)) - 16
    b = (16 + j) << (_FRAC - 4)
    s = ((m - b) << _FRAC) // (m + b)
    s2 = (s * s) >> _FRAC
    series, power, t = s, s, 3
    while power:
        power = (power * s2) >> _FRAC
        series += power // t
        t += 2
    return (65 - k) * _LN2 - _LN_TABLE[j] - 2 * series


def _ratio(weight: Any) -> Tuple[int, int]:
    """A weight as an exact fraction p/q. A float counts as the decimal it prints as."""
    if isinstance(weight, bool) or not isinstance(weight, (int, float, Decimal)):
        raise ValueError(f"a weight is a number, not {weight!r}")
    value = Decimal(repr(weight)) if isinstance(weight, float) else Decimal(weight)
    if not value.is_finite() or value < 0:
        raise ValueError(f"a weight is a finite number of 0 or more, not {weight!r}")
    return value.as_integer_ratio()


class Option(NamedTuple):
    """An option of a table with what a pick reads of it: its JSON text and its weight as the fraction p/q."""
    value: Any
    weight: Any
    text: str
    p: int
    q: int


def option(value: Any, weight: Any) -> Option:
    return Option(value, weight, _JSON.encode(value), *_ratio(weight))


def options_of(field: str, pairs: Iterable[Tuple[Any, Any]]) -> Tuple[Option, ...]:
    """(value, weight) pairs as options; a value listed twice is a ValueError."""
    out, seen = [], set()
    for value, weight in pairs:
        o = option(value, weight)
        if o.text in seen:
            raise ValueError(f"{field}: the option {value!r} is listed twice")
        seen.add(o.text)
        out.append(o)
    return tuple(out)


def pick_option(seed: int, field: str, options: Iterable[Option]) -> Any:
    """`pick` over options made by `option` or `options_of`, which hold no value twice."""
    seed, field_text = check_seed(seed), _field_text(field)
    best: Optional[list] = None  # [p, q, the draw, -ln(u) once computed, JSON text, value]
    for o in options:
        if o.p == 0:
            continue
        d, e = _digest(seed, field_text, o.text), None
        if best is not None:
            if o.p * best[1] == best[0] * o.q:
                if d < best[2] or (d == best[2] and o.text > best[4]):
                    continue
            else:
                e = _neg_ln_u(d)
                if best[3] is None:
                    best[3] = _neg_ln_u(best[2])
                mine, theirs = o.p * best[1] * best[3], best[0] * o.q * e
                if mine < theirs or (mine == theirs and o.text > best[4]):
                    continue
        best = [o.p, o.q, d, e, o.text, o.value]
    if best is None:
        raise ValueError(f"{field}: no option has a weight above 0")
    return best[5]


def pick(seed: int, field: str, options: Iterable[Tuple[Any, Any]]) -> Any:
    """The option with the highest score weight / -ln(u) among `options`, (option, weight) pairs.

    u comes from draw(seed, field, option). Two options of the same weight are compared by their
    draws, since the larger u has the larger score, and other scores as exact fractions; of two equal
    scores, the option whose JSON text sorts first wins. An option listed twice, or no weight above 0,
    is a ValueError.
    """
    return pick_option(seed, field, options_of(field, options))


def included(seed: int, field: str, o: Option) -> bool:
    """`include` for an option made by `option`."""
    if o.p > o.q:
        raise ValueError(f"{field}: a probability is at most 1, not {o.weight!r}")
    d = _digest(check_seed(seed), _field_text(field), o.text)
    return (2 * d + 1) * o.q < o.p << 65


def include(seed: int, field: str, value: Any, probability: Any) -> bool:
    """Whether `value` is in, with `probability` from 0 to 1: u from draw(seed, field, value) is below it.

    Each option has its own draw, so a change of one probability moves that option alone.
    """
    return included(seed, field, option(value, probability))
