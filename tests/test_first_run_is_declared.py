"""The first run's terms of use are the core's decision: already accepted, on every host.

On a new profile official Firefox opens the pre-onboarding modal (the terms of
use) over the page, and until someone accepts the page has no focus and gets no
mouse event. Every launch here is a new profile. The core
decides it, and by default nothing appears. Measured on official 159.0 with
coord/firstrun/first_run_probe.py (the reasons are next to the prefs in
prefs.py): `browser.preonboarding.enabled` false alone gives way to the legacy
data-reporting flow (a privacy tab, or a bar at 60 s that takes 40 px of
innerHeight); the two `termsofuse.accepted*` silence both flows.

The profile is also one already in use, so no launch of it puts a bar of the
first days over the page: the bar that offers the session of before, which
Firefox shows once after a normal quit, and the bar of a Linux without
unprivileged user namespaces, which no Windows has. Both take a strip of
innerHeight on the second launch of a profile that is kept.
"""
from __future__ import annotations

import datetime
import re
import sys

import pytest

from invisible_core._fpforge import generate_profile
from invisible_core.prefs import _BASELINE, translate_profile_to_prefs

from _engine_source import EngineSource

pytestmark = pytest.mark.unit
_SOURCE = EngineSource.pinned()

FIRST_RUN = {
    "browser.preonboarding.enabled": False,
    "termsofuse.acceptedVersion": 4,
    "termsofuse.acceptedDate": "1797336000000",
    "termsofuse.firstAcceptedDate": "1785573000000",
}

#: The prefs of a profile already in use that keep the bars of its second launch from the page.
PROFILE_IN_USE = {
    "browser.startup.couldRestoreSession.count": 2,
    "security.sandbox.warn_unprivileged_namespaces": False,
}
DECLARED = {**FIRST_RUN, **PROFILE_IN_USE}

#: The targeting of the rollout updated-privacy-notice-notification-dec-2026 (main/nimbus-desktop-experiments of
#: firefox.settings.services.mozilla.com): a Firefox of version 162 or later shows its bar to an acceptance older than this.
_NOTICE_SHOWN_TO_ACCEPTANCES_BEFORE = 1797249600000


@pytest.mark.parametrize("seed", [1, 7, 12, 29, 404])
@pytest.mark.parametrize("virtual_display", [False, True])
def test_always_emitted_and_equal_on_win32_and_linux(monkeypatch, seed, virtual_display):
    seen = {}
    for platform in ("win32", "linux"):
        monkeypatch.setattr(sys, "platform", platform)
        prefs = translate_profile_to_prefs(generate_profile(seed=seed), timezone="America/New_York",
                                           virtual_display=virtual_display)
        seen[platform] = {k: prefs.get(k, "<absent>") for k in DECLARED}
    assert seen["win32"] == DECLARED
    assert seen["linux"] == seen["win32"]


def test_declared_in_the_baseline_not_by_a_platform_table():
    for k, v in DECLARED.items():
        assert _BASELINE.get(k) == v, k
        assert type(_BASELINE[k]) is type(v), k


def test_a_new_profile_is_not_shown_the_updated_privacy_notice():
    """The bar takes a strip over the page at startup. What its targeting refuses is an acceptance at or after the
    threshold, and what it writes when shown keeps the first one: a profile that declares both has already seen it."""
    assert int(_BASELINE["termsofuse.acceptedDate"]) >= _NOTICE_SHOWN_TO_ACCEPTANCES_BEFORE
    assert int(_BASELINE["termsofuse.firstAcceptedDate"]) < _NOTICE_SHOWN_TO_ACCEPTANCES_BEFORE


def _firefox_js_int(text, name):
    m = re.search(r'^pref\("%s",\s*(\d+)\);' % re.escape(name), text, re.M)
    assert m, "%s not in firefox.js at %s" % (name, _SOURCE.commit)
    return int(m.group(1))


@pytest.mark.skipif(_SOURCE.unavailable() is not None, reason=_SOURCE.unavailable() or "")
def test_the_acceptance_is_still_valid_for_the_engines_firefox():
    """hasUserAcceptedCurrentTOU: a date from OLDEST_ALLOWED_TOU_ACCEPTANCE_YEAR
    on, and a version not below termsofuse.minimumVersion. A Firefox that raises
    the version fails here instead of bringing the modal back silently."""
    firefox_js = _SOURCE.show("browser/app/profile/firefox.js")
    policy = _SOURCE.show("toolkit/components/telemetry/app/TelemetryReportingPolicy.sys.mjs")
    assert firefox_js and policy, "sources not in %s" % _SOURCE.commit
    accepted = _BASELINE["termsofuse.acceptedVersion"]
    assert accepted >= _firefox_js_int(firefox_js, "termsofuse.minimumVersion")
    # the version a person who accepted the current terms holds, not a number above any
    assert accepted == _firefox_js_int(firefox_js, "termsofuse.currentVersion")
    oldest = int(re.search(r"OLDEST_ALLOWED_TOU_ACCEPTANCE_YEAR = (\d+);", policy).group(1))
    when = datetime.datetime.fromtimestamp(int(_BASELINE["termsofuse.acceptedDate"]) / 1000,
                                           datetime.timezone.utc)
    assert when.year >= oldest
    # the switch the pref drives is still read where the modal is decided
    assert 'getBoolPref("browser.preonboarding.enabled"' in policy


@pytest.mark.skipif(_SOURCE.unavailable() is not None, reason=_SOURCE.unavailable() or "")
def test_the_engine_still_decides_the_two_bars_by_these_prefs():
    """A Firefox that offers the session of before on another count, or warns about user namespaces without asking the
    pref, fails here instead of bringing a bar back over the page of a second launch."""
    firefox_js = _SOURCE.show("browser/app/profile/firefox.js")
    onboarding = _SOURCE.show("browser/components/asrouter/modules/OnboardingMessageProvider.sys.mjs")
    sandbox = _SOURCE.show("security/sandbox/common/SandboxUtils.sys.mjs")
    assert firefox_js and onboarding and sandbox, "sources not in %s" % _SOURCE.commit
    # the bar is offered while the count is 1, and a new profile starts below it
    assert "'browser.startup.couldRestoreSession.count'|preferenceValue == 1" in onboarding
    assert _firefox_js_int(firefox_js, "browser.startup.couldRestoreSession.count") == 0
    assert _BASELINE["browser.startup.couldRestoreSession.count"] > 1
    # the warning returns before it looks at the kernel when the pref is false
    assert '"security.sandbox.warn_unprivileged_namespaces"' in sandbox
    assert "if (!kSandboxUserNamespacesPrefValue) {" in sandbox
