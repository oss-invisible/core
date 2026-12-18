"""The one loader of the generator's tables (#419).

A table is a JSON file of `_fpforge/data`, written by a script of the repository from a pinned public source:

    {"_meta": {"source": ..., "sha256": ..., "script": ...},
     "kind": "one" | "each",
     "parents": ["gpu.class_tier", ...],
     "rows": [{"value": ..., "weight": ...}, ...]}

With parents, `rows` is a list of {"when": {parent: value, ...}, "options": [{"value": ..., "weight": ...}, ...]}, one
for each combination of the parents' values. A table of kind "one" gives one option, by `pick`; a table of kind "each"
gives every option whose weight, a probability, lets it in (`include`). Whether a table covers every combination its
parents can take is checked against the declarations of the fields (`_fields.check_tables`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Mapping, Sequence, Tuple

from ._draw import _JSON, _ratio

DATA = Path(__file__).resolve().parent / "data"

_META = ("source", "sha256", "script")
_KINDS = ("one", "each")


def text(value: Any) -> str:
    """The JSON text that tells a value apart from every other: 1, 1.0, true and "1" are four."""
    return _JSON.encode(value)


@dataclass(frozen=True)
class Table:
    name: str
    meta: Mapping[str, Any]
    kind: str
    parents: Tuple[str, ...]
    #: the JSON texts of the parents' values, in the order of `parents` -> the (value, weight) options
    options: Mapping[Tuple[str, ...], Tuple[Tuple[Any, Any], ...]]

    def rows(self, values: Sequence[Any]) -> Tuple[Tuple[Any, Any], ...]:
        """The options for these values of the parents; empty when the table has no row for them."""
        return self.options.get(tuple(text(v) for v in values), ())


def _options(name: str, kind: str, options: Any) -> Tuple[Tuple[Any, Any], ...]:
    if not isinstance(options, list) or not options:
        raise ValueError(f"{name}: a row set is a non-empty list of options")
    out, seen = [], set()
    for option in options:
        if not isinstance(option, dict) or set(option) != {"value", "weight"}:
            raise ValueError(f"{name}: an option is {{'value': ..., 'weight': ...}}, not {option!r}")
        p, q = _ratio(option["weight"])
        if kind == "each" and p > q:
            raise ValueError(f"{name}: the weight of an option of kind 'each' is a probability, not {option['weight']!r}")
        key = text(option["value"])
        if key in seen:
            raise ValueError(f"{name}: the option {option['value']!r} is listed twice")
        seen.add(key)
        out.append((option["value"], option["weight"]))
    if kind == "one" and not any(_ratio(w)[0] for _, w in out):
        raise ValueError(f"{name}: a row set of kind 'one' needs an option with a weight above 0")
    return tuple(out)


def parse(name: str, data: Any) -> Table:
    """The table `name` from its parsed JSON, or a ValueError that says what is wrong with it."""
    if not isinstance(data, dict):
        raise ValueError(f"{name}: a table is a JSON object")
    meta = data.get("_meta")
    if not isinstance(meta, dict) or any(not isinstance(meta.get(k), str) or not meta[k] for k in _META):
        raise ValueError(f"{name}: _meta names its {', '.join(_META)}")
    kind = data.get("kind", "one")
    if kind not in _KINDS:
        raise ValueError(f"{name}: kind is one of {_KINDS}, not {kind!r}")
    parents = data.get("parents", [])
    if not isinstance(parents, list) or not all(isinstance(p, str) and p for p in parents) \
            or len(set(parents)) != len(parents):
        raise ValueError(f"{name}: parents is a list of distinct field keys")
    rows = data.get("rows")
    options: Dict[Tuple[str, ...], Tuple[Tuple[Any, Any], ...]] = {}
    if not parents:
        options[()] = _options(name, kind, rows)
    else:
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{name}: rows is a non-empty list of {{'when': ..., 'options': ...}}")
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"when", "options"} or not isinstance(row["when"], dict) \
                    or set(row["when"]) != set(parents):
                raise ValueError(f"{name}: a row is {{'when': {{{', '.join(parents)}}}, 'options': [...]}}")
            key = tuple(text(row["when"][p]) for p in parents)
            if key in options:
                raise ValueError(f"{name}: two rows for {row['when']!r}")
            options[key] = _options(name, kind, row["options"])
    return Table(name=name, meta=dict(meta), kind=kind, parents=tuple(parents), options=options)


def load(name: str, directory: Path = DATA) -> Table:
    """The table `name` (`<directory>/<name>.json`), checked as `parse` checks it."""
    return parse(name, json.loads((directory / f"{name}.json").read_text(encoding="utf-8")))
