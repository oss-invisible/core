"""Two threads send on one Juggler pipe at once (the caller's input and the reader's screencast acknowledgements): every message reaches the other end whole.

Two writes that interleave splice two JSON messages into one line the browser cannot parse, and the command is lost in silence.
"""
from __future__ import annotations

import json
import os
import threading
import time

from invisible_core.juggler.connection import Connection

THREADS = 4
MESSAGES = 40
SIZE = 40_000
PIECE = 4096  # A write longer than PIPE_BUF goes out in pieces on Linux, and another writer's piece can come between two.


def test_the_messages_of_many_threads_never_splice(monkeypatch):
    read, write = os.pipe()
    written = os.write

    def in_pieces(fd, data):
        for start in range(0, len(data), PIECE):
            written(fd, data[start:start + PIECE])
            time.sleep(0)
        return len(data)

    # The pieces on every system, so the test says the same on Windows, whose pipes happen not to split a write.
    monkeypatch.setattr(os, "write", in_pieces)
    connection = Connection.__new__(Connection)
    connection._write_lock = threading.Lock()
    connection._lock = threading.Lock()
    connection._to_browser = write
    connection._error = None
    received = bytearray()

    def drain():
        while True:
            chunk = os.read(read, 4096)
            if not chunk:
                return
            received.extend(chunk)

    def send(thread):
        for number in range(MESSAGES):
            assert connection._write({"thread": thread, "number": number, "body": chr(ord("a") + thread) * SIZE})

    reader = threading.Thread(target=drain)
    reader.start()
    writers = [threading.Thread(target=send, args=(thread,)) for thread in range(THREADS)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()
    os.close(write)
    reader.join()
    os.close(read)

    lines = bytes(received).split(b"\0")
    assert lines.pop() == b""
    seen = [(message["thread"], message["number"]) for message in map(json.loads, lines)]
    assert sorted(seen) == [(thread, number) for thread in range(THREADS) for number in range(MESSAGES)]
