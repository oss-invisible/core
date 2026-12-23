"""Text with no family of its own takes `font.default.<language group>`.

Firefox's all.js gives that pref one value in its XP_WIN block and another in its
Unix desktop block for Devanagari only; the persona is Windows, so the package
declares the Windows value on every machine.
"""
from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs


def test_unstyled_devanagari_text_takes_sans_serif_as_on_windows():
    prefs = translate_profile_to_prefs(generate_profile(1), timezone="America/New_York")
    assert prefs.get("font.default.x-devanagari") == "sans-serif"
