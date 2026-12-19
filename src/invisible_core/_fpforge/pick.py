"""The one way the generator picks a row of a table (#419).

`pick` is weighted rendezvous hashing: every option scores weight / -ln(u), with u from its own
draw, and the highest score wins. A change of a table moves only the seeds that enter or leave the
rows that changed, and the order of the rows changes nothing. -ln(u) is computed in integers, so
every system gives the same bits: `math.log` comes from the platform's C library and is not
promised to. `include` lets an option in with a probability, by that option's own draw.
"""
from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Context, Decimal
from typing import Iterable, NamedTuple, Optional, Tuple

from .draw import check_seed, draw_of, field_text, text

#: -ln(u) is a fixed-point integer in units of 2**-96.
_FRAC = 96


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


def _ratio(weight: object) -> Tuple[int, int]:
    """A weight as an exact fraction p/q. A float counts as the decimal it prints as."""
    if isinstance(weight, bool) or not isinstance(weight, (int, float, Decimal)):
        raise ValueError(f"a weight is a number, not {weight!r}")
    value = Decimal(repr(weight)) if isinstance(weight, float) else Decimal(weight)
    if not value.is_finite() or value < 0:
        raise ValueError(f"a weight is a finite number of 0 or more, not {weight!r}")
    return value.as_integer_ratio()


class Option(NamedTuple):
    """An option of a table with what a pick reads of it: its JSON text and its weight as the fraction p/q."""
    value: object
    weight: object
    text: str
    p: int
    q: int


def option(value: object, weight: object) -> Option:
    return Option(value, weight, text(value), *_ratio(weight))


def options_of(field: str, pairs: Iterable[Tuple[object, object]]) -> Tuple[Option, ...]:
    """(value, weight) pairs as options; a value listed twice is a ValueError."""
    out, seen = [], set()
    for value, weight in pairs:
        o = option(value, weight)
        if o.text in seen:
            raise ValueError(f"{field}: the option {value!r} is listed twice")
        seen.add(o.text)
        out.append(o)
    return tuple(out)


def pick_option(seed: int, field: str, options: Iterable[Option]) -> object:
    """`pick` over options made by `option` or `options_of`, which hold no value twice."""
    seed, name = check_seed(seed), field_text(field)
    best: Optional[Option] = None
    best_d = 0
    best_log: Optional[int] = None  # -ln(u) of the best, computed the first time a score needs it
    for o in options:
        if o.p == 0:
            continue
        d = draw_of(seed, name, o.text)
        log: Optional[int] = None
        if best is not None:
            if o.p * best.q == best.p * o.q:
                if d < best_d or (d == best_d and o.text > best.text):
                    continue
            else:
                log = _neg_ln_u(d)
                if best_log is None:
                    best_log = _neg_ln_u(best_d)
                mine, theirs = o.p * best.q * best_log, best.p * o.q * log
                if mine < theirs or (mine == theirs and o.text > best.text):
                    continue
        best, best_d, best_log = o, d, log
    if best is None:
        raise ValueError(f"{field}: no option has a weight above 0")
    return best.value


def pick(seed: int, field: str, options: Iterable[Tuple[object, object]]) -> object:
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
    d = draw_of(check_seed(seed), field_text(field), o.text)
    return (2 * d + 1) * o.q < o.p << 65


def include(seed: int, field: str, value: object, probability: object) -> bool:
    """Whether `value` is in, with `probability` from 0 to 1: u from draw(seed, field, value) is below it.

    Each option has its own draw, so a change of one probability moves that option alone.
    """
    return included(seed, field, option(value, probability))
