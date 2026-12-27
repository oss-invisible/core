"""The engine's ``Page.getContentSecurityPolicy`` on the real browser: the enforced policy of a frame's document, as the engine
keeps it (``document.cspJSON``, which only chrome code reads). The Playwright wrapper asks it before ``set_content`` in a context
with ``bypass_csp``; this is the case that drives the command to the engine."""
from __future__ import annotations

import json
import os

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("_the_key_of_the_tests")]

SEED = 42
POLICY = "default-src 'none'; script-src 'self'"


def _binary() -> str:
    path = os.environ.get("INVPW_BINARY_PATH", "")
    if not path or not os.path.isfile(path):
        pytest.skip("INVPW_BINARY_PATH names no firefox binary")
    return path


@pytest.fixture(scope="module")
def browser(tmp_path_factory):
    from invisible_core import build_launch_env
    from invisible_core._fpforge import generate_profile
    from invisible_core.juggler.instance import launch
    from invisible_core.prefs import compose_session_prefs

    binary = _binary()
    profile = generate_profile(seed=SEED)
    prefs = dict(compose_session_prefs(profile, locale="en-US", timezone="America/New_York").prefs)
    launched = launch(binary, prefs=prefs, profile_dir=str(tmp_path_factory.mktemp("policy") / "p"),
                      env=build_launch_env(prefs, exit_has_no_ipv4=False), headless=True, seed=SEED, exit=None)
    try:
        yield launched
    finally:
        launched.close()


@pytest.mark.parametrize("markup,enforced", [
    ("<meta http-equiv='Content-Security-Policy' content=\"%s\"><p>x</p>" % POLICY, True),
    ("<p>x</p>", False),
])
def test_the_engine_answers_the_policy_of_a_frame(browser, markup, enforced):
    context = browser.new_context()
    try:
        page = context.new_page()
        page.lifecycle.goto("data:text/html," + markup.replace("#", "%23"), frame_id=page.main_frame_id)
        answer = page.send("Page.getContentSecurityPolicy", {"frameId": page.main_frame_id})
        policies = json.loads(answer["policy"]).get("csp-policies", [])
        if enforced:
            assert [p["default-src"] for p in policies] == [["'none'"]], policies
            assert not policies[0]["report-only"], policies
        else:
            assert policies == [], policies
    finally:
        context.close()
