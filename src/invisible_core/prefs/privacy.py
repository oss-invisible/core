"""The prefs of privacy: what a page may store (page-10), Firefox's protections and its own services (core-08)."""
from __future__ import annotations

from .._fpforge.declare import fixed, pref

NODES = (
    # A shipped Firefox runs at 5 (total cookie protection, firefox.js), not at the 0 of StaticPrefList.yaml: 0 turns
    # third-party partitioning off, which a page tests, and moves the order of the request headers. With storage on,
    # cookieEnabled, localStorage, sessionStorage and indexedDB all answer as retail.
    pref("network.cookie.cookieBehavior", ("hardware.storage_enabled",), lambda enabled: 5 if enabled else 2),
    pref("dom.storage.enabled", ("hardware.storage_enabled",), bool),
)

_PROTECTION = "retail Firefox 151's protection defaults; screen and touch are declared by the persona (core-14)"
_SAFEBROWSING = "ApplicationReputation.cpp sends the request without checking that the build has a key"
_SERVICES = "the product's own network services, measured against stock 151"

BASELINE = (
    # Firefox's own resistFingerprinting and fingerprintingProtection are off; the baseline protection is on as retail ships
    # it, keeping only its canvas target: EfficientCanvasRandomization appends a `deBG` chunk to every PNG a page encodes
    # (measured on signed retail 151.0, BuildID 20260516144017), and without it our PNGs were the only ones lacking it.
    fixed("privacy.resistFingerprinting", False, source=_PROTECTION),
    fixed("privacy.resistFingerprinting.letterboxing", False, source=_PROTECTION),
    fixed("privacy.fingerprintingProtection", False, source=_PROTECTION),
    fixed("privacy.fingerprintingProtection.pbmode", False, source=_PROTECTION),
    fixed("privacy.fingerprintingProtection.remoteOverrides.enabled", False, source=_PROTECTION),
    fixed("privacy.baselineFingerprintingProtection", True, source=_PROTECTION),
    # DeviceSensors on: the declared PC has no motion sensor, and Firefox's own gate (nsDeviceSensors.cpp,
    # IsSensorAllowedByPref) then registers no sensor and delivers no event, with DeviceMotionEvent and the ondevice*
    # attributes left where retail has them (the device.sensors.* prefs would remove the interfaces).
    fixed("privacy.baselineFingerprintingProtection.overrides", "-ScreenAvailToResolution,-MaxTouchPointsCollapse,+DeviceSensors", source=_PROTECTION),
    # The only exception to parity: without a key every download would POST the `no-google-safebrowsing-api-key` sentinel to
    # Google, which no retail emits. It comes out when the build carries the key file.
    fixed("browser.safebrowsing.downloads.remote.enabled", False, source=_SAFEBROWSING),
    # `dom.push.enabled` and `geo.enabled` stay on: off, they delete `PushManager` and `navigator.geolocation` from the page.
    # `permissions.default.geo` is deliberately not set: a page reads `denied` where a new profile answers `prompt`.
    # `services.settings.server` moves nothing on a RELEASE_OR_BETA build (services/settings/Utils.sys.mjs ignores it):
    # Remote Settings is queried, and neither it nor certificate revocation is turned off.
    fixed("dom.push.enabled", True, source=_SERVICES),
    fixed("geo.enabled", True, source=_SERVICES),
    fixed("services.settings.server", "", source=_SERVICES),
    fixed("browser.contentblocking.report.lockwise.enabled", False, source=_SERVICES),
    fixed("browser.contentblocking.report.monitor.enabled", False, source=_SERVICES),
)
