"""The one reader of the generator's data (#419): `load` for a table, `read` for a file that is not one.

A table is a JSON file of `_fpforge/data`, written by a script of the repository from a pinned public source:

    {"_meta": {"source": ..., "sha256": ..., "script": ...},
     "kind": "one" | "each",
     "parents": ["gpu.class_tier", ...],
     "rows": [{"value": ..., "weight": ...}, ...]}

With parents, `rows` is a list of {"when": {parent: value, ...}, "options": [{"value": ..., "weight": ...}, ...]}, one
for each combination of the parents' values. A table of kind "one" gives one option, by `pick`; a table of kind "each"
gives every option whose weight, a probability, lets it in (`include`). A file that misses one of the four keys, or
has another, does not load: nothing here has a default. Whether a table covers every combination its parents can take
is checked against the declarations of the fields (`generate.check_tables`). A table is frozen once loaded: its rows,
its options and their values, where a JSON object is a read-only mapping and a JSON array a tuple.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, Mapping, Sequence, Tuple

from .draw import text
from .pick import Option, option

DATA = Path(__file__).resolve().parent / "data"

_KEYS = ("_meta", "kind", "parents", "rows")
_META = ("source", "sha256", "script")
_KINDS = ("one", "each")


@dataclass(frozen=True)
class Table:
    name: str
    meta: Mapping[str, object]
    kind: str
    parents: Tuple[str, ...]
    #: the JSON texts of the parents' values, in the order of `parents` -> the options
    options: Mapping[Tuple[str, ...], Tuple[Option, ...]]

    def rows(self, values: Sequence[object]) -> Tuple[Option, ...]:
        """The options for these values of the parents, in the order of `parents`. A ValueError when the table has no
        row for them."""
        key = tuple(text(v) for v in values)
        if key not in self.options:
            raise ValueError(f"{self.name} has no row for " + ", ".join(f"{p}={v!r}" for p, v in zip(self.parents, values)))
        return self.options[key]


def _frozen(value: object) -> object:
    """`value` with every dict a read-only mapping and every list a tuple."""
    if isinstance(value, dict):
        return MappingProxyType({key: _frozen(v) for key, v in value.items()})
    if isinstance(value, list):
        return tuple(_frozen(v) for v in value)
    return value


def _options(name: str, kind: str, options: object) -> Tuple[Option, ...]:
    if not isinstance(options, list) or not options:
        raise ValueError(f"{name}: a row set is a non-empty list of options")
    out, seen = [], set()
    for entry in options:
        if not isinstance(entry, dict) or set(entry) != {"value", "weight"}:
            raise ValueError(f"{name}: an option is {{'value': ..., 'weight': ...}}, not {entry!r}")
        o = option(entry["value"], entry["weight"])
        if kind == "each" and o.p > o.q:
            raise ValueError(f"{name}: the weight of an option of kind 'each' is a probability, not {o.weight!r}")
        if o.text in seen:
            raise ValueError(f"{name}: the option {o.value!r} is listed twice")
        seen.add(o.text)
        out.append(o._replace(value=_frozen(o.value)))
    if kind == "one" and not any(o.p for o in out):
        raise ValueError(f"{name}: a row set of kind 'one' needs an option with a weight above 0")
    return tuple(out)


def parse(name: str, data: object) -> Table:
    """The table `name` from its parsed JSON, or a ValueError that says what is wrong with it."""
    if not isinstance(data, dict) or set(data) != set(_KEYS):
        raise ValueError(f"{name}: a table is a JSON object of {', '.join(_KEYS)}")
    meta = data["_meta"]
    if not isinstance(meta, dict) or any(k not in meta or not isinstance(meta[k], str) or not meta[k] for k in _META):
        raise ValueError(f"{name}: _meta names its {', '.join(_META)}")
    kind = data["kind"]
    if kind not in _KINDS:
        raise ValueError(f"{name}: kind is one of {_KINDS}, not {kind!r}")
    parents = data["parents"]
    if not isinstance(parents, list) or not all(isinstance(p, str) and p for p in parents) \
            or len(set(parents)) != len(parents):
        raise ValueError(f"{name}: parents is a list of distinct field keys")
    rows = data["rows"]
    options: Dict[Tuple[str, ...], Tuple[Option, ...]] = {}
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
    return Table(name=name, meta=MappingProxyType(dict(meta)), kind=kind, parents=tuple(parents),
                 options=MappingProxyType(options))


def load(name: str, directory: Path = DATA) -> Table:
    """The table `name` (`<directory>/<name>.json`), checked as `parse` checks it."""
    return parse(name, json.loads((directory / f"{name}.json").read_text(encoding="utf-8")))


def read(name: str, directory: Path = DATA) -> Mapping[str, Any]:
    """A file of the folder that is not a table of draws (`<directory>/<name>.json`): the JSON object it holds,
    frozen as the values of a table are. Read from the file on every call."""
    data = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{name}: a data file is a JSON object")
    frozen: Mapping[str, Any] = MappingProxyType({key: _frozen(value) for key, value in data.items()})
    return frozen
