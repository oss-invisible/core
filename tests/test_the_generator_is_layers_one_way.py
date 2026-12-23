"""The generator is layers, and an import goes down only (#419).

    draw      the only reader of the seed
    pick      the only weighted choice, on `draw`
    tables    the only loader of a table
    declare   what a field of the profile is: drawn, derived, constant or the seed
    palette   the colours a profile declares
    profile   the declarations of `Profile`
    generate  one loop over the declarations, and `generate_profile`
    possible  `generate_profile` of the package: the loop, and a pin that makes an impossible machine is refused

A module of `_fpforge/` imports only modules above it in this list, so there is no cycle. `draw`, `pick`, `tables`,
`declare` and `generate` import nothing else of invisible_core, `tables` only the reader of the data (`data`): what
they compute depends on their arguments and the data alone.
`prefs/` reads the profile and the declarations of a pref, and not the other layers.

Known-bad: `draw` importing `pick`; `declare` importing `generate`; a module of the package that has no layer; an
engine layer importing `prefs` or `constants`; `prefs/` importing `generate` or `tables`.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "invisible_core" / "_fpforge"
#: Lowest first: a module imports only the ones before it.
LAYERS = ("draw", "pick", "tables", "declare", "palette", "profile", "generate", "possible")
#: The layers that know no field and nothing of the rest of invisible_core.
ENGINE = ("draw", "pick", "tables", "declare", "generate")


def imports_of(source: str, module: str) -> set:
    """The modules `source`, the text of `invisible_core.<module>`, imports from invisible_core, as dotted names under
    it ("_fpforge.draw", "constants"), wherever the import statement is."""
    package = ["invisible_core"] + module.split(".")[:-1]
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            stem = ".".join(base + ([node.module] if node.module else []))
            # `from . import draw` names a module, `from .draw import text` a name of one
            names = [stem] if node.module else [f"{stem}.{a.name}" for a in node.names]
            if node.module:
                names += [f"{stem}.{a.name}" for a in node.names]
        else:
            continue
        found |= {n.split(".", 1)[1] for n in names if n.startswith("invisible_core.")}
    return found


def problems(graph: dict, layers=LAYERS, engine=ENGINE) -> list:
    """What breaks the layers in `graph`, {module of the package: the dotted names it imports}."""
    out = []
    for module in sorted(graph):
        if module not in layers:
            out.append(f"{module} has no layer")
            continue
        inside = {n.split(".")[1] for n in graph[module] if n.startswith("_fpforge.")}
        outside = {n.split(".")[0] for n in graph[module]} - {"_fpforge"}
        out += [f"{module} imports {name}, which is not under it" for name in sorted(inside & set(layers))
                if layers.index(name) >= layers.index(module)]
        if module == "tables":
            outside -= {"data"}
        if module in engine:
            out += [f"{module} imports {name}, outside the generator" for name in sorted(outside)]
    return out


def _graph() -> dict:
    return {p.stem: imports_of(p.read_text(encoding="utf-8"), f"_fpforge.{p.stem}")
            for p in sorted(PACKAGE.glob("*.py")) if p.stem != "__init__"}


def test_an_import_of_the_generator_goes_down_the_layers_only():
    graph = _graph()
    assert set(graph) == set(LAYERS)
    assert problems(graph) == []
    # the layers are read, not assumed: the loop does import what it loops over
    assert {"_fpforge.declare", "_fpforge.pick", "_fpforge.tables", "_fpforge.profile"} <= graph["generate"]
    assert "_fpforge.draw" in graph["pick"] and "_fpforge.declare" in graph["profile"]


def test_prefs_reads_the_profile_and_not_the_layers_under_it():
    modules = sorted((PACKAGE.parent / "prefs").glob("*.py"))
    assert [m.stem for m in modules] == ["__init__", "desktop", "fonts", "gpu", "media", "navigator", "network",
                                          "privacy", "product", "screen", "session"]
    for module in modules:
        source = module.read_text(encoding="utf-8")
        inside = {n for n in imports_of(source, "prefs." + module.stem) if n.split(".")[0] == "_fpforge"}
        assert inside and not {n.split(".")[1] for n in inside if "." in n} & (set(LAYERS) - {"declare", "profile"}), module


def test_no_module_of_the_generator_parses_a_file_itself():
    """`json` is the draw's, which writes the text of a value with it: a file of `data/` is read by `invisible_core.data`
    (tests/test_the_data_have_one_reader.py)."""
    modules = [*PACKAGE.glob("*.py"), PACKAGE.parent / "_webgl_personas.py"]
    with_json = set()
    for module in modules:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        if "json" in names:
            with_json.add(module.stem)
    assert with_json == {"draw"}
    assert "data" in imports_of((PACKAGE.parent / "_webgl_personas.py").read_text(encoding="utf-8"), "_webgl_personas")


@pytest.mark.parametrize("graph, said", [
    ({"draw": {"_fpforge.pick"}, "pick": {"_fpforge.draw"}}, "draw imports pick"),
    ({"declare": {"_fpforge.generate"}}, "declare imports generate"),
    ({"profile": {"_fpforge.profile"}}, "profile imports profile"),
    ({"sampler": set()}, "sampler has no layer"),
    ({"tables": {"constants"}}, "tables imports constants, outside the generator"),
    ({"draw": {"data"}}, "draw imports data, outside the generator"),
    ({"generate": {"prefs"}}, "generate imports prefs, outside the generator"),
])
def test_an_edge_against_the_layers_is_seen(graph, said):
    assert any(said in p for p in problems(graph))


def test_the_imports_are_read_wherever_they_are_written():
    source = ("from . import pick\nfrom .draw import text\nfrom .. import _retail\nfrom ..constants import TASKBAR_PX\n"
              "import invisible_core.prefs\n\ndef f():\n    from invisible_core._fpforge.generate import TABLES\n")
    assert imports_of(source, "_fpforge.x") >= {"_fpforge.pick", "_fpforge.draw", "_retail", "constants", "prefs",
                                                 "_fpforge.generate"}
    assert problems({"x": imports_of(source, "_fpforge.x")}, layers=("draw", "pick", "x", "generate"), engine=("x",)) == [
        "x imports generate, which is not under it", "x imports _retail, outside the generator",
        "x imports constants, outside the generator", "x imports prefs, outside the generator"]
