"""The GPU a page reads is declared as the data hold it: nothing moves a value after it is read.

`ALIASED_POINT_SIZE_RANGE` (33901) and `ALIASED_LINE_WIDTH_RANGE` (33902) are Float32Array by the WebGL specification,
and the engine builds the array of the pref a value is in (`int2_params` makes an Int32Array, `float_params` a
Float32Array). Measured 2026-08-09 against retail Firefox 151: a page reads the type with one instanceof. JSON has one
number type, so the pool file is where the two go in the float list.
"""
from __future__ import annotations

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.data import read
from invisible_core.constants import MSAA_SAMPLES
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit

FLOAT_PAIRS = {"33901", "33902"}


def _enums(value):
    return {entry.split("|", 1)[0] for entry in value.split(",") if entry}


@pytest.mark.parametrize("system", ["win", "mac", "lin"])
def test_every_persona_of_the_pool_holds_its_float_pairs_as_floats(system):
    for persona in read("webgl_gpu_pool")[system]:
        prefs = persona["prefs"]
        assert not _enums(prefs["zoom.stealth.webgl.int2_params"]) & FLOAT_PAIRS, persona["renderer_out"]
        assert FLOAT_PAIRS <= _enums(prefs["zoom.stealth.webgl.float_params"]), persona["renderer_out"]


def test_the_samples_of_the_profile_and_of_the_pref_are_one_constant():
    profile = generate_profile(42)
    declared = translate_profile_to_prefs(profile, timezone="America/New_York")
    assert (profile.webgl.msaa_samples, declared["webgl.msaa-samples"]) == (MSAA_SAMPLES, MSAA_SAMPLES)
    assert declared["webgl.msaa-force"] is True
