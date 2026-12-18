"""A field of the profile is declared once, on its dataclass, and the profile is computed from the declarations (#419).

Each field of a group of `Profile` (gpu, screen, ...) and each field of `Profile` itself is one of:

- `drawn(table, parents=...)`: an option of a table, by `pick`, among the options for its parents' values. Fields
  drawn together (`joint`, the screen: width, height and scale) are one option of one table, whose value holds each
  of them by name. A table of kind "each" gives a list: every option its probability lets in.
- `derived(fn, parents=...)`: a function of its parents.
- `constant(value, source=...)`: one truth, with its source. It is the dataclass's default.
- `the_seed()`: the seed itself.

The declarations are the registry: the order of the computation, the keys a pin may name, the construction of the
profile and the judge's list of fields come from them. `pref=False` declares a field no pref reads; it is not pinned.

A pin is an intervention. It sets its field before the fields that read it: its children read the pinned value, the
derived fields are computed again from it, and its parents are not drawn again to explain it. The fields drawn with a
pinned one keep the options that agree with every pin, and the same pick chooses among them. When no option agrees,
or a child has no row for a pinned value, the ValueError names the keys to pin together.
"""
from __future__ import annotations

import dataclasses
import typing
from dataclasses import MISSING, dataclass, field, is_dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from ._draw import Option, check_seed, included, pick_option
from ._tables import Table

_KEY = "invisible_core.declared"


@dataclass(frozen=True)
class Declared:
    kind: str  # "drawn", "derived", "constant" or "seed"
    parents: Tuple[str, ...] = ()
    table: Optional[str] = None
    joint: Optional[str] = None
    fn: Optional[Callable[..., Any]] = None
    source: str = ""
    pref: bool = True
    check: Optional[Callable[[Any], Any]] = None


def drawn(table: str, *, parents: Sequence[str] = (), joint: Optional[str] = None, pref: bool = True,
          check: Optional[Callable[[Any], Any]] = None) -> Any:
    """A field drawn from `table`; `joint` names the draw it shares with the other fields of one option."""
    return field(metadata={_KEY: Declared("drawn", tuple(parents), table=table, joint=joint, pref=pref,
                                          check=check)})


def derived(fn: Callable[..., Any], *, parents: Sequence[str], source: str, pref: bool = True,
            check: Optional[Callable[[Any], Any]] = None) -> Any:
    """A field that is `fn` of its parents' values, in the order of `parents`."""
    return field(metadata={_KEY: Declared("derived", tuple(parents), fn=fn, source=source, pref=pref,
                                          check=check)})


def constant(value: Any, *, source: str, pref: bool = True, check: Optional[Callable[[Any], Any]] = None) -> Any:
    """A field with one truth, `value`, from `source`."""
    return field(default=value, metadata={_KEY: Declared("constant", source=source, pref=pref, check=check)})


def the_seed() -> Any:
    """The field that holds the seed of the profile."""
    return field(metadata={_KEY: Declared("seed", pref=False)})


@dataclass(frozen=True)
class Field:
    key: str  # "screen.width", or "dark_theme" for a field of Profile itself
    name: str
    group: Optional[str]
    type: Any
    declared: Declared
    value: Any  # a constant's value, MISSING for the others


@dataclass(frozen=True)
class Registry:
    profile: type
    groups: Mapping[str, type]
    #: parents before children, and the fields of one joint draw side by side
    fields: Tuple[Field, ...]

    def field(self, key: str) -> Optional[Field]:
        return next((f for f in self.fields if f.key == key), None)

    def pinnable(self) -> Tuple[str, ...]:
        return tuple(sorted(f.key for f in self.fields if f.declared.pref and f.declared.kind != "seed"))


def _node(f: Field) -> str:
    return "joint " + f.declared.joint if f.declared.joint else f.key


def _ordered(found: List[Field]) -> Tuple[Field, ...]:
    keys = {f.key for f in found}
    members: Dict[str, List[Field]] = {}
    for f in found:
        members.setdefault(_node(f), []).append(f)
    nodes = {f.key: _node(f) for f in found}
    needs: Dict[str, set] = {}
    for node, fs in members.items():
        if len({(f.declared.table, f.declared.parents) for f in fs}) > 1:
            raise ValueError(f"the fields of the {node} name one table and one list of parents")
        needs[node] = set()
        for f in fs:
            for parent in f.declared.parents:
                if parent not in keys:
                    raise ValueError(f"{f.key}: its parent {parent} is not a field")
                if nodes[parent] == node:
                    raise ValueError(f"{f.key}: its parent {parent} is drawn with it")
                needs[node].add(nodes[parent])
    order: List[Field] = []
    done: set = set()
    pending = list(members)
    while pending:
        ready = next((n for n in pending if needs[n] <= done), None)
        if ready is None:
            raise ValueError("the parents of " + ", ".join(pending) + " make a cycle")
        pending.remove(ready)
        done.add(ready)
        order.extend(members[ready])
    return tuple(order)


def _declared(key: str, f: dataclasses.Field, group: Optional[str], kind: Any) -> Field:
    declared = f.metadata.get(_KEY)
    if not isinstance(declared, Declared):
        raise TypeError(f"{key} is not declared: drawn, derived, constant or the_seed")
    if declared.kind == "constant" and f.default is MISSING:
        raise TypeError(f"{key}: a constant has its value")
    return Field(key, f.name, group, kind, declared, f.default if declared.kind == "constant" else MISSING)


def registry(profile: type) -> Registry:
    """The fields of `profile` and of each of its groups (the fields that are dataclasses), in their order."""
    hints = typing.get_type_hints(profile)
    found: List[Field] = []
    groups: Dict[str, type] = {}
    for f in dataclasses.fields(profile):
        kind = hints[f.name]
        if is_dataclass(kind):
            groups[f.name] = kind
            inner = typing.get_type_hints(kind)
            found.extend(_declared(f"{f.name}.{g.name}", g, f.name, inner[g.name]) for g in dataclasses.fields(kind))
        else:
            found.append(_declared(f.name, f, None, kind))
    return Registry(profile, groups, _ordered(found))


# ── the values ─────────────────────────────────────────────────────────────

def _checked(f: Field, value: Any) -> Any:
    return f.declared.check(value) if f.declared.check else value


def _typed(f: Field, value: Any, what: str) -> Any:
    """A value given for the field, by a pin or a table: its check first, which knows the field's own values and
    says what they are, then its type."""
    value = _checked(f, value)
    kind = f.type
    if kind is bool:
        ok = isinstance(value, bool)
    elif kind is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif kind is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        value = float(value) if ok else value
    elif kind is str:
        ok = isinstance(value, str)
    elif kind is tuple:
        ok = isinstance(value, (tuple, list))
        value = tuple(value) if ok else value
    else:
        ok = True
    if not ok:
        raise ValueError(f"{what} {f.key}: {value!r} is not a {getattr(kind, '__name__', kind)}")
    return value


def _rows(f: Field, table: Table, values: Mapping[str, Any]) -> Tuple[Option, ...]:
    parents = f.declared.parents
    rows = table.rows([values[p] for p in parents])
    if not rows:
        raise ValueError(f"pin {f.key} together with {', '.join(parents)}: {table.name} has no row for "
                         + ", ".join(f"{p}={values[p]!r}" for p in parents))
    return rows


def _joint(seed: int, group: Sequence[Field], table: Table, values: Mapping[str, Any],
           pin: Mapping[str, Any]) -> Dict[str, Any]:
    pinned = {m.name: _typed(m, pin[m.key], "pin") for m in group if m.key in pin}
    if len(pinned) == len(group):
        return {m.key: pinned[m.name] for m in group}
    rows = _rows(group[0], table, values)
    agree = [o for o in rows if all(o.value[name] == value for name, value in pinned.items())]
    if not agree:
        offered = "; ".join(f"{m.key} is one of {sorted({o.value[m.name] for o in rows}, key=repr)}"
                            for m in group if m.name in pinned)
        raise ValueError(f"pin {', '.join(m.key for m in group)} together: no option of {table.name} has "
                         + ", ".join(f"{m.key}={pinned[m.name]!r}" for m in group if m.name in pinned)
                         + f". In it, {offered}")
    row = pick_option(seed, group[0].declared.joint, agree)
    return {m.key: pinned[m.name] if m.name in pinned else row[m.name] for m in group}


def _one(seed: int, f: Field, tables: Mapping[str, Table], values: Mapping[str, Any],
         pin: Mapping[str, Any]) -> Any:
    declared = f.declared
    if declared.kind == "seed":
        return seed
    if f.key in pin:
        return _typed(f, pin[f.key], "pin")
    if declared.kind == "constant":
        return f.value
    if declared.kind == "derived":
        return _checked(f, declared.fn(*(values[p] for p in declared.parents)))
    table = tables[declared.table]
    rows = _rows(f, table, values)
    if table.kind == "each":
        return [o.value for o in rows if included(seed, f.key, o)]
    return pick_option(seed, f.key, rows)


def compute(reg: Registry, tables: Mapping[str, Table], seed: int,
            pin: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """{key: value} of every field for `seed`, with `pin` as interventions."""
    seed = check_seed(seed)
    pin = dict(pin or {})
    allowed = set(reg.pinnable())
    for key in pin:
        if key not in allowed:
            reason = "no pref reads this field" if reg.field(key) else "no field has this key"
            raise ValueError(f"pin {key!r}: {reason}. A pin names one of: {', '.join(sorted(allowed))}")
    values: Dict[str, Any] = {}
    fields, i = reg.fields, 0
    while i < len(fields):
        f = fields[i]
        if f.declared.joint:
            n = 1
            while i + n < len(fields) and fields[i + n].declared.joint == f.declared.joint:
                n += 1
            values.update(_joint(seed, fields[i:i + n], tables[f.declared.table], values, pin))
            i += n
        else:
            values[f.key] = _one(seed, f, tables, values, pin)
            i += 1
    return values


def build(reg: Registry, values: Mapping[str, Any]) -> Any:
    """The profile, and its groups, from {key: value}."""
    top: Dict[str, Any] = {}
    grouped: Dict[str, Dict[str, Any]] = {group: {} for group in reg.groups}
    for f in reg.fields:
        if f.group is None:
            top[f.name] = values[f.key]
        else:
            grouped[f.group][f.name] = values[f.key]
    for group, kind in reg.groups.items():
        top[group] = kind(**grouped[group])
    return reg.profile(**top)


# ── the tables against the declarations ────────────────────────────────────

def _options_of(f: Field, group: Sequence[Field], table: Table, world: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The values the field (or its joint draw) can take in `world`: one dict per option above weight 0."""
    rows = table.rows([world[p] for p in f.declared.parents])
    if not rows:
        raise ValueError(f"{table.name} has no row for "
                         + ", ".join(f"{p}={world[p]!r}" for p in f.declared.parents))
    live = [o.value for o in rows if o.p]
    if f.declared.joint:
        return [{m.key: value[m.name] for m in group} for value in live]
    return [{f.key: value} for value in live]


def _worlds(reg: Registry, tables: Mapping[str, Table], keys: Sequence[str]) -> List[Dict[str, Any]]:
    """Every combination of values the fields `keys` and their ancestors can take together."""
    by_key = {f.key: f for f in reg.fields}
    needed = set()
    stack = list(keys)
    while stack:
        key = stack.pop()
        if key in needed:
            continue
        needed.add(key)
        f = by_key[key]
        stack.extend(f.declared.parents)
        if f.declared.joint:
            stack.extend(g.key for g in reg.fields if g.declared.joint == f.declared.joint)
    worlds: List[Dict[str, Any]] = [{}]
    done = set()
    for f in reg.fields:
        if f.key not in needed or f.key in done:
            continue
        declared = f.declared
        if declared.kind == "seed" or (declared.kind == "drawn" and tables[declared.table].kind == "each"):
            raise ValueError(f"{f.key} cannot be a parent: it is not one of a known set of values")
        group = [g for g in reg.fields if declared.joint and g.declared.joint == declared.joint] or [f]
        done.update(g.key for g in group)
        grown = []
        for world in worlds:
            if declared.kind == "constant":
                options = [{f.key: f.value}]
            elif declared.kind == "derived":
                options = [{f.key: declared.fn(*(world[p] for p in declared.parents))}]
            else:
                options = _options_of(f, group, tables[declared.table], world)
            grown.extend({**world, **option} for option in options)
        worlds = grown
    return worlds


def check_tables(reg: Registry, tables: Mapping[str, Table]) -> None:
    """Every drawn field names a table that exists, of its own kind, with the parents it declares and options of its
    type, and that table has a row for every combination of values its parents can take. A ValueError otherwise."""
    seen = set()
    for f in reg.fields:
        declared = f.declared
        if declared.kind != "drawn" or (declared.joint and declared.joint in seen):
            continue
        group = [g for g in reg.fields if declared.joint and g.declared.joint == declared.joint] or [f]
        if declared.joint:
            seen.add(declared.joint)
        table = tables.get(declared.table)
        if table is None:
            raise ValueError(f"{f.key}: no table {declared.table}")
        if table.parents != declared.parents:
            raise ValueError(f"{f.key}: {table.name} is conditioned on {list(table.parents)}, the field on "
                             f"{list(declared.parents)}")
        if table.kind == "each" and declared.joint:
            raise ValueError(f"{f.key}: a joint draw takes one option")
        for options in table.options.values():
            for value in (o.value for o in options):
                if declared.joint:
                    if not isinstance(value, dict) or set(value) != {m.name for m in group}:
                        raise ValueError(f"{table.name}: an option of the {_node(f)} holds "
                                         f"{sorted(m.name for m in group)}, not {value!r}")
                    for m in group:
                        _typed(m, value[m.name], table.name + ":")
                elif table.kind == "one":
                    _typed(f, value, table.name + ":")
        if declared.parents:
            for world in _worlds(reg, tables, declared.parents):
                if not table.rows([world[p] for p in declared.parents]):
                    raise ValueError(f"{table.name} has no row for "
                                     + ", ".join(f"{p}={world[p]!r}" for p in declared.parents))
