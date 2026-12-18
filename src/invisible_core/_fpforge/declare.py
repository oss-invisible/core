"""A field of the profile is declared once, on its dataclass (#419).

Each field of a group of `Profile` (gpu, screen, ...) and each field of `Profile` itself is one of:

- `drawn(table, parents=...)`: an option of a table, by `pick`, among the options for its parents' values. Fields
  drawn together (`joint`, the screen: width, height and scale) are one option of one table, whose value holds each
  of them by name. A table of kind "each" gives a list: every option its probability lets in.
- `derived(fn, parents=...)`: a function of its parents.
- `constant(value, source=...)`: one truth, with its source. It is the dataclass's default.
- `the_seed()`: the seed itself.

The declarations are the registry: the order of the computation, the keys a pin may name, the construction of the
profile and the judge's list of fields come from them. `pref=False` declares a field no pref reads; it is not pinned.
"""
from __future__ import annotations

import dataclasses
import typing
from dataclasses import MISSING, dataclass, field, is_dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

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


def node(f: Field) -> str:
    """What is computed in one step: a field, or the joint draw it shares with others."""
    return "joint " + f.declared.joint if f.declared.joint else f.key


def _ordered(found: List[Field]) -> Tuple[Field, ...]:
    keys = {f.key for f in found}
    members: Dict[str, List[Field]] = {}
    for f in found:
        members.setdefault(node(f), []).append(f)
    nodes = {f.key: node(f) for f in found}
    needs: Dict[str, set] = {}
    for name, fs in members.items():
        if len({(f.declared.table, f.declared.parents) for f in fs}) > 1:
            raise ValueError(f"the fields of the {name} name one table and one list of parents")
        needs[name] = set()
        for f in fs:
            for parent in f.declared.parents:
                if parent not in keys:
                    raise ValueError(f"{f.key}: its parent {parent} is not a field")
                if nodes[parent] == name:
                    raise ValueError(f"{f.key}: its parent {parent} is drawn with it")
                needs[name].add(nodes[parent])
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
    if _KEY not in f.metadata:
        raise TypeError(f"{key} is not declared: drawn, derived, constant or the_seed")
    declared = f.metadata[_KEY]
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
