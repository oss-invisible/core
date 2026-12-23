"""Every `WGPU_*` name the engine's own wgpu code knows is one the core takes out of the engine's environment.

The engine leaves Mozilla's reads of these variables as they are, so a name the filter did not cover would carry a value of the host into WebGPU.
The names are read from the sources of the engine's commit (`STEALTH_FIREFOX_SRC`), so a port to a new Firefox tag checks its own wgpu.
"""
from __future__ import annotations

import pytest

from _engine_source import EngineSource
from invisible_core._engine_env import without_the_hosts

pytestmark = pytest.mark.unit

_SOURCE = EngineSource.pinned()


def test_every_wgpu_name_in_the_engines_sources_is_removed_at_launch():
    why = _SOURCE.unavailable()
    if why:
        pytest.skip(why)
    found = _SOURCE.grep(r"WGPU_[A-Z0-9_]+", ["third_party/rust/wgpu*", "gfx/wgpu_bindings"])
    assert found is not None, "git grep failed on the engine's sources"
    names = set(found.split())
    assert "WGPU_TRACE" in names, "the sources did not answer the name the engine is known to read: %d names" % len(names)
    left = sorted(without_the_hosts({name: "1" for name in names}))
    assert not left, "the engine knows these variables and the core passes them on: %r" % (left,)
