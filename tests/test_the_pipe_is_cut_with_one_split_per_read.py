"""The reader cut one message at a time from the front of what it had read, and
each cut copied all the rest again: a read of 64 KiB full of small events was
copied a hundred times over, and every read of a large message scanned and
copied everything already received (F545).

What is asserted is how many bytes are copied, never a time, and that the
messages come out whole, in order, however the pipe cuts them.
"""
from __future__ import annotations

import os
import random
import threading
import types

import pytest

from invisible_core.juggler import connection

pytestmark = pytest.mark.unit

NUL = connection.NUL


class Counted(bytes):
    """What the pipe hands out, counting the bytes of every copy made of it by
    cutting it or by adding to it."""

    copied = 0

    @classmethod
    def made(cls, data):
        cls.copied += len(data)
        return cls(data)

    def split(self, separator=None, maxsplit=-1):
        return [Counted.made(part) for part in bytes.split(self, separator, maxsplit)]

    def __add__(self, other):
        return Counted.made(bytes(self) + bytes(other))

    def __radd__(self, other):
        return Counted.made(bytes(other) + bytes(self))


def _read(monkeypatch, reads):
    """Run the reader over `reads`, and give what it delivered."""
    pending = list(reads)
    read_end, write_end = os.pipe()
    os.close(write_end)
    monkeypatch.setattr(connection.os, "read", lambda fd, size: pending.pop(0) if pending else b"")
    delivered = []
    stand_in = types.SimpleNamespace(
        _closed=False, _from_browser=read_end, _lock=threading.Lock(), _pending={}, _error=None,
        announce_closed=lambda: None, _deliver=delivered.append)
    connection.Connection._read_loop(stand_in)
    return delivered


def _cut(stream, sizes):
    reads, at = [], 0
    while at < len(stream):
        size = next(sizes)
        reads.append(Counted(stream[at:at + size]))
        at += size
    return reads


def _forever(size):
    while True:
        yield size


def _stream(messages):
    return b"".join(message + NUL for message in messages)


@pytest.mark.parametrize("messages, read_size", [
    ([b"x" * 300] * 2000, 65536),
    ([b"y" * (8 * 1024 * 1024)], 65536),
], ids=["small events", "one large message"])
def test_the_bytes_of_the_pipe_are_copied_about_once(monkeypatch, messages, read_size):
    stream = _stream(messages)
    reads = _cut(stream, _forever(read_size))
    Counted.copied = 0
    assert [bytes(m) for m in _read(monkeypatch, reads)] == messages
    assert Counted.copied <= len(stream)


@pytest.mark.parametrize("reads, messages", [
    ([b"one\0two\0"], [b"one", b"two"]),
    ([b"on", b"e\0tw", b"o\0"], [b"one", b"two"]),
    ([b"one", b"\0", b"two", b"\0"], [b"one", b"two"]),
    ([b"one\0", b"two", b"", b"\0"], [b"one"]),
    ([b"\0", b"\0\0one\0\0", b"\0two\0"], [b"one", b"two"]),
    ([b"one\0two"], [b"one"]),
    ([b"one\0\0"], [b"one"]),
])
def test_the_messages_come_out_as_they_were_written(monkeypatch, reads, messages):
    assert [bytes(m) for m in _read(monkeypatch, [Counted(r) for r in reads])] == messages


def test_any_cutting_of_a_stream_gives_the_same_messages_in_the_same_order(monkeypatch):
    chance = random.Random(545)
    for _ in range(200):
        messages = [bytes([chance.randrange(1, 256)]) * chance.choice([1, 2, 7, 500, 5000])
                    for _ in range(chance.randrange(1, 40))]
        sizes = iter(lambda: chance.choice([1, 2, 3, 64, 701, 65536]), None)
        assert [bytes(m) for m in _read(monkeypatch, _cut(_stream(messages), sizes))] == messages
