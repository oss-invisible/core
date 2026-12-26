"""F447: `isUserVerifyingPlatformAuthenticatorAvailable()` was answered by webauthn.dll of the host, so it said what the
machine under the browser has, and `False` on every Linux. The seed declares it now; the engine asks the pref
`zoom.stealth.webauthn.platform_authenticator` before the host."""
from __future__ import annotations

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

PREF = "zoom.stealth.webauthn.platform_authenticator"


@pytest.mark.parametrize("declared", [True, False])
def test_the_pref_of_the_platform_authenticator_is_the_declared_one(declared):
    profile = generate_profile(42, pin={"hardware.platform_authenticator": declared})
    assert translate_profile_to_prefs(profile, timezone="America/New_York")[PREF] == int(declared)


def test_the_seeds_declare_both():
    assert {translate_profile_to_prefs(generate_profile(s), timezone="America/New_York")[PREF] for s in range(64)} == {0, 1}
