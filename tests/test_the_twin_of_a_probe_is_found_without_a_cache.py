"""The twin of a probe is found without a cache.

WHY: a launch must leave no state behind in the core, and ``urllib.parse.urlsplit`` keeps an ``lru_cache`` of what it parsed. The twin
of a probe (the same host on port 80, through the same proxy) is built from the URL of an echo by ``_geo._host_and_path``, which parses
with ``str.partition`` and keeps nothing. ``urlsplit`` is the oracle here, and only here.
"""
from __future__ import annotations

import urllib.parse
import uuid

import pytest

from invisible_core import _geo

pytestmark = pytest.mark.unit

#: The forms of an echo the tests of the road put in place of the real ones (``tests/_tunnel_lab.py``), and a URL with no path.
LAB_FORMS = ("https://127.0.0.1:8443/trace", "https://[::1]:8443/trace", "https://echo4.invalid:8443/name", "https://1.1.1.1")
ECHOES = tuple(url for table in (_geo._LITERAL_ECHOES, _geo._NAME_ECHOES) for urls in table.values() for url in urls) + LAB_FORMS


def _oracle(url: str) -> tuple[str, str]:
    parts = urllib.parse.urlsplit(url)
    return parts.hostname, parts.path or "/"


@pytest.mark.parametrize("url", ECHOES)
def test_the_host_and_the_path_of_an_echo_are_what_urlsplit_reads(url):
    assert _geo._host_and_path(url) == _oracle(url)


@pytest.mark.parametrize("url", ECHOES)
def test_the_twin_of_an_echo_is_the_same_host_in_plain_text_without_its_port(url):
    host, path = _oracle(url)
    assert _geo._port_80_url(url) == f"http://{host if ':' not in host else '[' + host + ']'}{path}"


def test_finding_the_twin_of_a_probe_leaves_nothing_in_the_cache_of_urlsplit():
    fresh = [f"https://{uuid.uuid4().hex}.invalid:8443/{uuid.uuid4().hex}" for _ in range(8)]
    before = urllib.parse.urlsplit.cache_info().currsize
    for url in fresh:
        _geo._port_80_url(url)
        _geo._host_and_path(url)
    assert urllib.parse.urlsplit.cache_info().currsize == before, "the twin of a probe filled the cache of urlsplit"
