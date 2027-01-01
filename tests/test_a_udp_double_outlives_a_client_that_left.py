"""A UDP double of the lab goes on answering after a client that left.

On Windows a reply that reaches a socket already closed makes a later read of the
SAME socket raise ``ConnectionResetError`` (10054). A loop that ends on it leaves
the server deaf, and the next test reads a difference no browser made.
"""
import ast
import pathlib
import socket
import threading

import pytest
from _udp_gateway import _MAGIC, FakeStun

_TESTS = pathlib.Path(__file__).resolve().parent


def _catches(handler, name):
    kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return handler.type is None or any(isinstance(k, ast.Name) and k.id == name for k in kinds)


def _goes_on_after_a_reset(node):
    for handler in node.handlers:
        if _catches(handler, "ConnectionResetError"):
            return isinstance(handler.body[-1], ast.Continue)
        if _catches(handler, "OSError"):
            return False   # the wider handler comes first and takes the reset
    return False


def _reads(node):
    return [c for c in ast.walk(node)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "recvfrom"]


def test_every_udp_read_of_the_tests_goes_on_after_a_client_that_left():
    bare, seen = [], 0
    for path in sorted(_TESTS.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        kept = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Try) and _goes_on_after_a_reset(node):
                kept.update(id(c) for stmt in node.body for c in _reads(stmt))
        for call in _reads(tree):
            seen += 1
            if id(call) not in kept:
                bare.append("%s:%d" % (path.name, call.lineno))
    assert seen >= 3, "the reads of tests/_udp_gateway.py are not found: %d" % seen
    assert not bare, "a recvfrom loop must take ConnectionResetError as 'the next one': %s" % ", ".join(bare)


@pytest.mark.timeout(60)   # a bound for a hang only: a loopback answer is immediate
def test_the_stun_double_answers_after_a_reply_that_reached_nobody():
    before = set(threading.enumerate())
    server = FakeStun("198.51.100.7")
    (serving,) = set(threading.enumerate()) - before
    gone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    gone.bind(("127.0.0.1", 0))
    nobody = gone.getsockname()
    gone.close()
    server._sock.sendto(b"a reply to a client that left", nobody)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.bind(("127.0.0.1", 0))

        def ring_when_the_double_stops(address):
            serving.join()   # returns only if the double stops serving
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as bell:
                bell.sendto(b"", address)   # an empty datagram, so the read below ends instead of waiting for ever

        threading.Thread(target=ring_when_the_double_stops, args=(client.getsockname(),), daemon=True).start()
        for n in (1, 2):
            txid = bytes([n]) * 12
            client.sendto(b"\x00\x01\x00\x00" + _MAGIC + txid, server.address)
            reply = client.recv(2048)
            assert reply[8:20] == txid, "the double did not answer request %d" % n
