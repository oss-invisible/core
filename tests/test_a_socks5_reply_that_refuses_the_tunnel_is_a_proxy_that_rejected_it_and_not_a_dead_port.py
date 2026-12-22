"""The refusal of a SOCKS5 proxy to open a tunnel is read as ``proxy_rejected``, with its reply code, and not as a connection that failed.

WHY: a SOCKS5 proxy that answers reply 2 ("connection not allowed by ruleset") to a request makes PySocks raise an error whose text is the
reply, ``0x02: Connection not allowed by ruleset``; ``requests`` wraps it in a ``ConnectionError`` like the one of a closed port. Until now
``_classify`` read it as ``connect_failed``, whose advice is "nothing accepted a connection at the proxy host:port", which is false: the proxy
answered. The text of each reply is the one PySocks writes (``socks.SOCKS5_ERRORS``), so the case below breaks if the library words it
otherwise.
"""
from __future__ import annotations

import pytest
import requests
import socks

pytestmark = pytest.mark.unit


def _wrapped(text: str) -> requests.exceptions.ConnectionError:
    """What ``requests`` raises for a reply of the proxy: the text of the cause as urllib3 writes it for a SOCKS connection."""
    return requests.exceptions.ConnectionError(
        "SOCKSHTTPSConnectionPool(host='echo.invalid', port=443): Max retries exceeded with url: / "
        "(Caused by NewConnectionError('<urllib3.contrib.socks.SOCKSHTTPSConnection object>: "
        "Failed to establish a new connection: %s'))" % text)


def test_reply_2_of_pysocks_is_a_proxy_that_rejected_the_tunnel_and_not_a_failed_connection():
    from invisible_core import _geo
    exc = _wrapped("0x02: Connection not allowed by ruleset")
    assert isinstance(exc, requests.exceptions.ConnectionError), "it arrives as the same class as a dead port"
    assert _geo._classify(exc) == ("proxy_rejected", "proxy answered reply 2 to CONNECT")


@pytest.mark.parametrize("code", sorted(socks.SOCKS5_ERRORS))
def test_every_reply_code_of_socks5_that_pysocks_names_is_a_proxy_that_rejected_the_tunnel(code):
    """The reply codes 1 to 8, in the words PySocks writes them with (``{:#04x}: {text}``): none of them is a dead port."""
    from invisible_core import _geo
    text = "{:#04x}: {}".format(code, socks.SOCKS5_ERRORS[code])
    assert _geo._classify(_wrapped(text)) == ("proxy_rejected", "proxy answered reply %d to CONNECT" % code), text


def test_the_text_of_a_proxy_that_could_not_be_reached_stays_a_failed_connection():
    """The control: PySocks says it could not connect to the proxy itself with a text that carries ``Connection refused`` too, and it is a
    port nothing listens at."""
    from invisible_core import _geo
    exc = requests.exceptions.ConnectTimeout(
        "SOCKSHTTPSConnectionPool(host='echo.invalid', port=443): Max retries exceeded with url: / (Caused by "
        "ProxyConnectionError('Error connecting to SOCKS5 proxy 127.0.0.1:1: [Errno 111] Connection refused'))")
    assert _geo._classify(exc)[0] == "connect_failed"


def test_a_refusal_of_a_proxy_over_http_keeps_its_class_and_its_code():
    from invisible_core import _geo
    exc = requests.exceptions.ProxyError("Caused by ProxyError('Unable to connect to proxy', OSError('Tunnel connection failed: 403 Forbidden'))")
    assert _geo._classify(exc) == ("proxy_rejected", "proxy answered 403 to CONNECT")


def test_the_reply_is_read_before_the_arm_of_the_dead_port():
    """The order is load-bearing: the arm of ``ConnectionError`` would take the reply otherwise (the same hierarchy as ``ProxyError``)."""
    import inspect
    from invisible_core import _geo
    source = inspect.getsource(_geo._classify)
    assert source.index("_SOCKS5_REPLY") < source.index("requests.exceptions.ConnectionError")
