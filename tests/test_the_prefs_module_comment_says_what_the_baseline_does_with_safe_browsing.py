"""The module comment of prefs.py says what the baseline does with Safe Browsing.

The baseline leaves Safe Browsing as a Firefox has it (the switches of the malware, phishing and download protection are not declared, so
Gecko's defaults hold) and turns off one thing, the remote check of a download, for the reason written beside that pref. The module comment
said "safebrowsing disabled": a reader who trusted it took the product for a browser that asks Google nothing, which it is not.
"""
import invisible_core.prefs as prefs


def test_the_module_comment_says_safe_browsing_is_on_but_for_the_remote_check_of_a_download():
    switches = sorted(k for k in prefs._BASELINE if k.startswith("browser.safebrowsing.") and k.endswith(".enabled"))
    assert switches == ["browser.safebrowsing.downloads.remote.enabled"], switches
    assert prefs._BASELINE["browser.safebrowsing.downloads.remote.enabled"] is False
    comment = " ".join(prefs.__doc__.split())
    assert "safebrowsing disabled" not in comment, "the module comment says Safe Browsing is disabled; the baseline leaves it on"
    assert "Safe Browsing as in a Firefox but for the remote check of a download" in comment
