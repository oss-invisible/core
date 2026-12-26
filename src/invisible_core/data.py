"""The one reader of the data the core ships (#419): the JSON files of `data/`.

`data/machine/` is what a machine is drawn from: the tables of draws (`_fpforge/tables.py`, each written by a script
of `scripts/tables/` from a pinned public source) and the measures beside them. `data/retail/` is what a capture of
retail Firefox decides, written by `scripts/retail/gen_tables.py` from a dated capture under `captures/` (see
`docs/retail-captures.md` and `captures/pinned.json`) and never edited by hand. `data/exit/` is where a session is when
its exit says no place (`_exit_place`), written by `scripts/tables/hidden_location.py`.

Every file says where it comes from (`_provenance`). Every call reads the file (the core keeps no cache), and a module that needs a value at import reads it once into its
own constant. `read` gives the value frozen: a JSON object is a read-only mapping and a JSON array a tuple.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import MappingProxyType
from typing import Any

DATA = Path(__file__).resolve().parent / "data"
MACHINE = DATA / "machine"
RETAIL = DATA / "retail"
EXIT = DATA / "exit"


def frozen(value: Any) -> Any:
    """`value` with every dict a read-only mapping and every list a tuple."""
    if isinstance(value, dict):
        return MappingProxyType({key: frozen(v) for key, v in value.items()})
    if isinstance(value, list):
        return tuple(frozen(v) for v in value)
    return value


def _provenance(name: str, value: Any) -> None:
    """A ValueError unless `value` says where it comes from: `_meta.source`, and `_meta.script` naming the script of
    the repository that writes the file, with the `_meta.sha256` of what that script reads. A file no script writes
    says `"script": null` and why in `_meta."no script"`, and names no sha256 (the list of those files is closed, in
    `tests/test_the_data_have_one_reader.py`)."""
    meta = value.get("_meta") if isinstance(value, dict) else None
    if not isinstance(meta, dict) or not _words(meta.get("source")) or "script" not in meta:
        raise ValueError(f"{name}: a data file says its _meta.source and _meta.script")
    if meta["script"] is None:
        if not _words(meta.get("no script")) or "sha256" in meta:
            raise ValueError(f'{name}: with no script, _meta says why in "no script" and names no sha256')
    elif not _words(meta["script"]) or not _words(meta.get("sha256")):
        raise ValueError(f"{name}: _meta names its script and the sha256 of what the script reads")


def _words(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def document(name: str, folder: Path = MACHINE) -> Any:
    """The parsed `<folder>/<name>.json`, its provenance checked, a new object on every call: what `tables` checks
    and freezes itself."""
    value = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    _provenance(name, value)
    return value


def read(name: str, folder: Path = MACHINE) -> Any:
    """`<folder>/<name>.json`, frozen."""
    return frozen(document(name, folder))
