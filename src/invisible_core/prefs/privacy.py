"""The prefs of what a page may store (page-10)."""
from __future__ import annotations

from .._fpforge.declare import pref

NODES = (
    # A shipped Firefox runs at 5 (total cookie protection, firefox.js), not at the 0 of StaticPrefList.yaml: 0 turns
    # third-party partitioning off, which a page tests, and moves the order of the request headers. With storage on,
    # cookieEnabled, localStorage, sessionStorage and indexedDB all answer as retail.
    pref("network.cookie.cookieBehavior", ("hardware.storage_enabled",), lambda enabled: 5 if enabled else 2),
    pref("dom.storage.enabled", ("hardware.storage_enabled",), bool),
)
