"""A field of the profile is declared once, on its dataclass (#419).

Each field of a group of `Profile` (gpu, screen, ...) and each field of `Profile` itself is one of:

- `drawn(table, parents=...)`: an option of a table, by `pick`, among the options for its parents' values. A table of
  kind "each" gives a list: every option its probability lets in. Values that are one row together (the screen: its
  width, its height and its scale) are one field, whose type is a frozen dataclass, a record.
- `part(of)`: one value of a record, the attribute of the field's own name. It is what a pref reads and what a pin
  names; the record is pinned through its parts.
- `derived(fn, parents=...)`: a function of its parents.
- `constant(value, source=...)`: one truth, with its source. It is the dataclass's default.
- `the_seed()`: the seed itself.

Each of them takes `domain=`, the values the field can take on a real Windows machine: `one_of(...)`, `between(lo, hi)`
or `matching(pattern)`. Each says in `source=` where its limits are known from; a limit with no source is "our limit on the
pin", with what a value beyond it would do. A value outside it, given by a pin, a table, a derivation or a constant, is refused by the
generator with the field and the domain in the message (`generate._typed`, `generate.check_tables`). Every field a pin
may name has one (`tests/test_a_value_outside_its_domain_is_refused.py`). A field of a tuple has the domain of each
element. `check=` is for what a domain cannot say: a record's `check` reads the whole record.

A pref is declared apart, by `pref(name, parents, fn)` or `fixed(name, value, source=...)`, in the modules of
`invisible_core.prefs`, which compose the prefs from them.

The declarations are the registry: the order of the computation, the keys a pin may name, the construction of the
profile and the judge's list of fields come from them. `pref=False` declares a field no pref reads; it is not pinned.
"""
from __future__ import annotations

import dataclasses
import re
import typing
from dataclasses import MISSING, dataclass, field, is_dataclass
from types import MappingProxyType
from typing import Any, Callable, Dict, Generic, List, Mapping, Optional, Sequence, Set, Tuple, Type, TypeVar

_KEY = "invisible_core.declared"

#: The class of a profile, and the type of a constant.
P = TypeVar("P")
T = TypeVar("T")
#: A check of a field: it returns the value given, or raises a ValueError that says what the field takes.
Check = Callable[[Any], Any]


def _same(a: object, b: object) -> bool:
    """Equal, and both bools or neither: for Python True is 1."""
    return isinstance(a, bool) == isinstance(b, bool) and a == b


@dataclass(frozen=True)
class Domain:
    """The values a field can take: `one_of` its `values`, `between` `lo` and `hi`, or `matching` a pattern."""
    kind: str  # "one_of", "between" or "matching"
    values: Tuple[Any, ...] = ()
    lo: Optional[float] = None
    hi: Optional[float] = None
    pattern: str = ""
    #: For a "matching" text of records: the function that parts it, and the pattern is each record's.
    each: Optional[Callable[[str], List[str]]] = None
    #: Where the limits are known from, or what a value beyond them would do.
    source: str = ""

    def holds(self, value: object) -> bool:
        """Whether `value` is in the domain; for a tuple or a list, whether each element is."""
        if isinstance(value, (tuple, list)):
            return all(self.holds(v) for v in value)
        if self.kind == "one_of":
            return any(_same(value, v) for v in self.values)
        if self.kind == "between":
            return (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and self.lo is not None and self.hi is not None and self.lo <= value <= self.hi)
        if not isinstance(value, str):
            return False
        # The empty text of records is a list of none; a text that parts into no record is matched whole, and refused.
        texts = [value] if self.each is None else (self.each(value) or [value]) if value else []
        return all(re.fullmatch(self.pattern, text, re.DOTALL) is not None for text in texts)

    def __str__(self) -> str:
        if self.kind == "one_of":
            return "one of " + ", ".join(repr(v) for v in self.values)
        if self.kind == "between":
            return f"between {self.lo!r} and {self.hi!r}"
        return f"a text {'' if self.each is None else 'of records '}that matches {self.pattern!r}"


def _sourced(source: str) -> str:
    if not source.strip():
        raise ValueError("a domain says where its limits are known from")
    return source


def one_of(*values: Any, source: str) -> Domain:  # noqa: ANN401
    """The domain of the listed values, and only them."""
    if not values:
        raise ValueError("one_of names at least one value")
    return Domain("one_of", values=tuple(values), source=_sourced(source))


def between(lo: float, hi: float, *, source: str) -> Domain:
    """The domain of the numbers from `lo` to `hi`, both included."""
    if not lo <= hi:
        raise ValueError(f"between {lo!r} and {hi!r}: the first is not above the second")
    return Domain("between", lo=lo, hi=hi, source=_sourced(source))


def matching(pattern: str, *, source: str, each: Optional[Callable[[str], List[str]]] = None) -> Domain:
    """The domain of the texts that `pattern` matches whole (a newline is matched by `.`), or with `each` the texts whose
    every record it matches, `each(text)` being the records. For a text that has a format and no list of values: a
    manifest, a palette, a list of voices."""
    re.compile(pattern)
    return Domain("matching", pattern=pattern, each=each, source=_sourced(source))


@dataclass(frozen=True)
class Content:
    """The content area a record gives a page, in CSS pixels, so that a client that asks for a viewport can be given a
    record that holds it. `area_of(record, *read)` is the one derivation of that area, the one the profile declares it
    with; `reads` are keys of constants it also reads, which a pin of the same key moves."""
    area_of: Callable[..., Tuple[int, int]]
    reads: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Declared:
    kind: str  # "drawn", "part", "derived", "constant" or "seed"
    parents: Tuple[str, ...] = ()
    table: Optional[str] = None
    fn: Optional[Callable[..., Any]] = None
    source: str = ""
    pref: bool = True
    check: Optional[Check] = None
    domain: Optional[Domain] = None
    content: Optional[Content] = None


# A declaration is the default of its field, as `dataclasses.field` is, so `drawn`, `part`, `derived` and `the_seed`
# are typed as that field's own type, which is any type: `Any`. A constant is typed as its value.

def drawn(table: str, *, parents: Sequence[str] = (), pref: bool = True, check: Optional[Check] = None,
          domain: Optional[Domain] = None, content: Optional[Content] = None) -> Any:  # noqa: ANN401
    """A field drawn from `table`. A field whose type is a record is pinned through its parts: `pref=False`, and its
    `check` reads the whole record. `content` says what area of the page a record gives: a viewport asked for is
    drawn only among the records that hold it."""
    return field(metadata={_KEY: Declared("drawn", tuple(parents), table=table, pref=pref, check=check,
                                          domain=domain, content=content)})


def part(of: str, *, pref: bool = True, check: Optional[Check] = None,
         domain: Optional[Domain] = None) -> Any:  # noqa: ANN401
    """A field that is one value of the record `of`: the attribute of the field's own name."""
    return field(metadata={_KEY: Declared("part", (of,), pref=pref, check=check, domain=domain)})


def derived(fn: Callable[..., Any], *, parents: Sequence[str], source: str, pref: bool = True,
            check: Optional[Check] = None, domain: Optional[Domain] = None) -> Any:  # noqa: ANN401
    """A field that is `fn` of its parents' values, in the order of `parents`."""
    return field(metadata={_KEY: Declared("derived", tuple(parents), fn=fn, source=source, pref=pref,
                                          check=check, domain=domain)})


def constant(value: T, *, source: str, pref: bool = True, check: Optional[Check] = None,
             domain: Optional[Domain] = None) -> T:
    """A field with one truth, `value`, from `source`."""
    declared: T = field(default=value, metadata={_KEY: Declared("constant", source=source, pref=pref, check=check,
                                                                domain=domain)})
    return declared


def the_seed() -> Any:  # noqa: ANN401
    """The field that holds the seed of the profile."""
    return field(metadata={_KEY: Declared("seed", pref=False)})


# ── a pref: a node that is not a field ─────────────────────────────────────

def _unchanged(value: T) -> T:
    return value


@dataclass(frozen=True)
class Pref:
    """A pref of the browser: `fn` of the values of the fields `parents`, in that order, and of nothing else."""
    name: str
    parents: Tuple[str, ...]
    fn: Callable[..., Any]
    source: str = ""
    #: "linux" or "win32" for a pref only one engine reads; None for both.
    on: Optional[str] = None
    #: The field of the persona file that changes this pref while the browser runs; "" for a pref that holds from the
    #: next start. `persona_file` reads the list of the prefs that change from here and nowhere else.
    live: str = ""


def pref(name: str, parents: Sequence[str], fn: Callable[..., Any] = _unchanged, *, on: Optional[str] = None,
         live: str = "") -> Pref:
    """The pref `name`, computed from the fields `parents`; with one parent and no `fn`, the field itself."""
    return Pref(name, tuple(parents), fn, on=on, live=live)


def fixed(name: str, value: Any, *, source: str, on: Optional[str] = None) -> Pref:  # noqa: ANN401
    """A pref with one truth, `value`, from `source`."""
    return Pref(name, (), lambda: value, source, on)


@dataclass(frozen=True)
class PrefBlock:
    """Prefs whose names are in the value of their parents: `fn` of those values gives {name: value}. Every name starts
    with one of `names`, and none is the name of a node or of a pref of the baseline."""
    parents: Tuple[str, ...]
    fn: Callable[..., Mapping[str, Any]]
    names: Tuple[str, ...]


def pref_block(parents: Sequence[str], fn: Callable[..., Mapping[str, Any]], *, names: Sequence[str]) -> PrefBlock:
    """The prefs `fn` names under the prefixes `names`, computed from the fields `parents`."""
    return PrefBlock(tuple(parents), fn, tuple(names))


@dataclass(frozen=True)
class Field:
    key: str  # "screen.width", or "dark_theme" for a field of Profile itself
    name: str
    group: Optional[str]
    type: Any  # the annotation of the field: a class, or a construct of `typing`
    declared: Declared
    value: object  # a constant's value, MISSING for the others


@dataclass(frozen=True)
class Registry(Generic[P]):
    profile: Type[P]
    groups: Mapping[str, type]
    #: parents before children
    fields: Tuple[Field, ...]
    #: the key of a record -> its parts, in the order of the record's attributes
    parts: Mapping[str, Tuple[Field, ...]]

    def field(self, key: str) -> Optional[Field]:
        return next((f for f in self.fields if f.key == key), None)

    def pinnable(self) -> Tuple[str, ...]:
        return tuple(sorted(f.key for f in self.fields if f.declared.pref and f.declared.kind != "seed"))


def _ordered(found: List[Field]) -> Tuple[Field, ...]:
    """`found` with every field after its parents, otherwise in the order it is declared."""
    keys = {f.key for f in found}
    for f in found:
        for parent in f.declared.parents:
            if parent not in keys:
                raise ValueError(f"{f.key}: its parent {parent} is not a field")
    order: List[Field] = []
    done: Set[str] = set()
    pending = list(found)
    while pending:
        ready = next((f for f in pending if set(f.declared.parents) <= done), None)
        if ready is None:
            raise ValueError("the parents of " + ", ".join(f.key for f in pending) + " make a cycle")
        pending.remove(ready)
        done.add(ready.key)
        order.append(ready)
    return tuple(order)


def _is_record(kind: object) -> bool:
    return is_dataclass(kind) and isinstance(kind, type)


def _parts(fields: Sequence[Field]) -> Dict[str, Tuple[Field, ...]]:
    """{the key of a record: its parts}. A record is a drawn field whose type is a frozen dataclass; every attribute
    of it is the part of that name, of that type, and nothing else is a part."""
    by_key = {f.key: f for f in fields}
    found: Dict[str, List[Field]] = {f.key: [] for f in fields if f.declared.kind == "drawn" and _is_record(f.type)}
    for f in fields:
        if f.declared.kind != "part":
            continue
        of = f.declared.parents[0]
        if of not in found:
            raise ValueError(f"{f.key}: it is a part of {of}, which is not a field drawn as a record")
        found[of].append(f)
    out: Dict[str, Tuple[Field, ...]] = {}
    for key, parts in found.items():
        record = by_key[key]
        if record.declared.pref:
            raise ValueError(f"{key}: a record is pinned through its parts, so it is declared with pref=False")
        if not record.type.__dataclass_params__.frozen:
            raise ValueError(f"{key}: a record is a frozen dataclass, and {record.type.__name__} is not")
        hints = typing.get_type_hints(record.type)
        named = {p.name: p for p in parts}
        attributes = [a.name for a in dataclasses.fields(record.type)]
        if len(named) != len(parts) or set(named) != set(attributes) or any(named[a].type != hints[a] for a in attributes):
            raise ValueError(f"{key}: the parts of a {record.type.__name__} are its attributes "
                             f"{attributes}, each of its own type; declared: {sorted(p.key for p in parts)}")
        out[key] = tuple(named[a] for a in attributes)
    return out


def _declared(key: str, f: dataclasses.Field[Any], group: Optional[str], kind: object) -> Field:
    if _KEY not in f.metadata:
        raise TypeError(f"{key} is not declared: drawn, part, derived, constant or the_seed")
    declared = f.metadata[_KEY]
    if declared.kind == "constant" and f.default is MISSING:
        raise TypeError(f"{key}: a constant has its value")
    return Field(key, f.name, group, kind, declared, f.default if declared.kind == "constant" else MISSING)


def registry(profile: Type[P]) -> Registry[P]:
    """The fields of `profile` and of each of its groups (its fields that are dataclasses and declare nothing), parents
    first."""
    if not is_dataclass(profile):
        raise TypeError(f"{profile.__name__} is not a dataclass")
    hints = typing.get_type_hints(profile)
    found: List[Field] = []
    groups: Dict[str, type] = {}
    for f in dataclasses.fields(profile):
        kind = hints[f.name]
        if _is_record(kind) and _KEY not in f.metadata:
            groups[f.name] = kind
            inner = typing.get_type_hints(kind)
            found.extend(_declared(f"{f.name}.{g.name}", g, f.name, inner[g.name]) for g in dataclasses.fields(kind))
        else:
            found.append(_declared(f.name, f, None, kind))
    ordered = _ordered(found)
    return Registry(profile, MappingProxyType(groups), ordered, MappingProxyType(_parts(ordered)))
