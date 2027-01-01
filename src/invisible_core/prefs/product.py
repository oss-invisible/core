"""Firefox's own settings for every session: first run, brand, keys, processes, updates (core-08)."""
from __future__ import annotations

from .._fpforge.declare import fixed

_CSS = "retail Firefox 151.0 has `field-sizing`; this source tree defaults it to false"
_WELCOME = "a browser its person has used before: no welcome window, no default-browser question"
_IN_USE = ("a profile its person already uses: no first-days notice over the page, on any launch of it, on any system "
           "(test_first_run_is_declared.py)")
_BRAND = "browser/branding/official/pref/firefox-branding.js (test_brand_prefs_are_the_cores.py)"
_LOGIN = "DefaultLaunchOnLogin's own record that the decision was taken (Firefox 157)"
_TERMS = "TelemetryReportingPolicy.sys.mjs, measured on official 159.0 (test_first_run_is_declared.py)"
_NOTICE = ("Nimbus rollout updated-privacy-notice-notification-dec-2026 (main/nimbus-desktop-experiments of "
           "firefox.settings.services.mozilla.com): its targeting and what its bar writes when it is shown")
_KEYS = "the keys every retail Firefox carries in omni.ja, byte for byte"
_FISSION = "desktop Firefox's Fission defaults (test_fission_strategy1_prefs.py)"
_UPLOAD = "BackgroundParentImpl::RecvPFileCreatorConstructor; not readable from a page"
_DEBUGGER = "a page must not see the automation's debugger (the engine's patch)"
_UPDATE = "the seal pins the binary: a caller's own Firefox must not update from under it"

BASELINE = (
    fixed("layout.css.field-sizing.enabled", True, source=_CSS),
    fixed("browser.shell.checkDefaultBrowser", False, source=_WELCOME),
    fixed("browser.aboutwelcome.enabled", False, source=_WELCOME),
    fixed("browser.startup.upgradeDialog.enabled", False, source=_WELCOME),
    fixed("browser.aboutConfig.showWarning", False, source=_WELCOME),
    fixed("browser.translations.enable", False, source=_WELCOME),
    # The profile is one already in use. After a normal quit Firefox offers the session of before in a bar over the page,
    # once: it shows the bar while this count is 1, and writes 2 when it has. A profile in use has been offered it, and
    # that is the state of every profile after its first two launches. A page cannot tell which launch of a profile it is,
    # and the declared state is the same on every system.
    fixed("browser.startup.couldRestoreSession.count", 2, source=_IN_USE),
    # Where Linux gives no unprivileged user namespaces, Firefox puts a bar over the page that says so. No Windows has it.
    fixed("security.sandbox.warn_unprivileged_namespaces", False, source=_IN_USE),
    # The engine is built with Mozilla's unofficial branding, so the official values are declared here. The welcome page is
    # "" instead: every launch is a new profile, and the official one would open the first run in every session.
    fixed("devtools.selfxss.count", 0, source=_BRAND),
    fixed("app.releaseNotesURL", "https://www.firefox.com/%LOCALE%/firefox/%VERSION%/releasenotes/?utm_source=firefox-browser&utm_medium=firefox-desktop&utm_campaign=whatsnew", source=_BRAND),
    fixed("app.releaseNotesURL.aboutDialog", "https://www.firefox.com/%LOCALE%/firefox/%VERSION%/releasenotes/?utm_source=firefox-browser&utm_medium=firefox-desktop&utm_campaign=about-dialog", source=_BRAND),
    fixed("startup.homepage_welcome_url", "", source=_BRAND),
    # Without it every new profile writes a Run key for the binary, and Windows starts it at sign-in.
    fixed("browser.startup.windowsLaunchOnLogin.alreadyApplied", True, source=_LOGIN),
    # The terms of use are already accepted: on a new profile official Firefox opens a modal over the page, which then has
    # no focus and no mouse events. The acceptance needs both the date and the version, and must be in user.js before the
    # window exists.
    fixed("browser.preonboarding.enabled", False, source=_TERMS),
    fixed("termsofuse.acceptedVersion", 4, source=_TERMS),
    # And the notice of the updated privacy terms is already seen. The rollout updated-privacy-notice-notification-dec-2026
    # shows a bar over the page at startup to a Firefox of version 162 or later whose acceptance is older than
    # 1797249600000. The bar itself writes, when it is shown, the first acceptance and the time it was shown: these two.
    fixed("termsofuse.acceptedDate", "1797336000000", source=_NOTICE),
    fixed("termsofuse.firstAcceptedDate", "1785573000000", source=_NOTICE),
    # Read by the engine's StealthApiKeys.sys.mjs. Without a declaration it returns "" and turns the provider off.
    fixed("zoom.stealth.apikey.google_location_service", "AIzaSyB0mAay6Zu8JTU8XTQtXJLri9eY9wISq6o", source=_KEYS),
    fixed("zoom.stealth.apikey.google_safebrowsing", "AIzaSyC7jsptDS3am4tPx4r3nxis7IMjBc5Dovo", source=_KEYS),
    fixed("zoom.stealth.apikey.mozilla", "7e40f68c-7938-4c5d-9f95-e61647c213eb", source=_KEYS),
    # One content process per site. `fission.autostart.session` is not declared: the parent writes it at startup.
    fixed("fission.autostart", True, source=_FISSION),
    fixed("fission.webContentIsolationStrategy", 1, source=_FISSION),
    fixed("dom.ipc.processCount.webIsolated", 4, source=_FISSION),
    # Without it `set_input_files()` fails: Juggler builds the File in the content process.
    fixed("dom.file.createInChild", True, source=_UPLOAD),
    fixed("zoom.stealth.debugger.force_detach", True, source=_DEBUGGER),
    fixed("app.update.auto", False, source=_UPDATE),
)
