"""A retail Firefox in use answers a localized or a legacy family name at the first read: its loader has run."""
from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs


def test_the_engine_never_defers_the_load_of_the_other_family_names():
    prefs = translate_profile_to_prefs(generate_profile(seed=42), timezone="America/New_York")
    assert prefs["gfx.font_loader.delay"] == 0
