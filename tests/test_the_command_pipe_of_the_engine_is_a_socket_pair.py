"""The command pipe of the engine is a socket pair on POSIX, one pair a direction, so the engine can end its own read.

The pipe of Juggler unblocks its reader thread with `shutdown()`, which works on a socket and fails (ENOTSOCK) on a descriptor
made by `os.pipe()`: with a pipe, a browser that leaves by itself stays in that read until Firefox's own exit limit ends it, over
a minute later and with a crash; with a socket pair it exits with code 0 in under a second. Windows cancels the read and keeps its
pipes. The stream the browser prints (stdout, stderr) stays a pipe.

A socket is not a pipe in three ways a client can meet, and each has its test: a peer that leaves with a command unread answers the
next write ECONNRESET and not EPIPE, a new socket takes the program's `socket.setdefaulttimeout`, and its buffer has another size.
"""
import json
import os
import subprocess
import sys
import textwrap
import threading

import pytest

from invisible_core.juggler import connection as connection_module

pytestmark = pytest.mark.unit

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX spawn: Windows keeps its pipes")

SPAWN = textwrap.dedent('''
    import hashlib, os, signal, socket, sys, threading
    from invisible_core.juggler import connection

    def spawn(engine):
        return connection._spawn_posix(sys.executable, ["-c", engine], dict(os.environ))
''')


def program(parent: str) -> str:
    done = subprocess.run([sys.executable, "-c", SPAWN + textwrap.dedent(parent)], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, "the launch failed: %s" % done.stderr.strip().splitlines()[-3:]
    return done.stdout.strip()


@posix
def test_the_engine_can_end_its_own_read_with_a_shutdown():
    """What the engine does when the browser leaves by itself: a thread is in `read` on fd 3, nothing is coming, and `shutdown`
    on that descriptor must make the read return the end of the stream."""
    said = program(r'''
        engine = """
    import os, socket, threading
    got = []
    reader = threading.Thread(target=lambda: got.append(os.read(3, 64)), daemon=True)
    reader.start()
    reader.join(0.5)
    try:
        socket.socket(fileno=os.dup(3)).shutdown(socket.SHUT_RDWR)
        how = 'shut down'
    except OSError as error:
        how = 'shutdown refused, errno %d' % error.errno
    reader.join(10)
    os.write(4, ('%s; %s' % (how, 'the read returned %r' % got[0] if got else 'the read is still blocked')).encode())
    os._exit(0)
    """
        our_write, our_read, process = spawn(engine)
        print(os.read(our_read, 200).decode())
        process.wait(timeout=20)
    ''')
    assert said == "shut down; the read returned b''", said


@posix
def test_an_engine_that_leaves_with_a_command_unread_ends_the_stream_and_closes_the_pipe():
    """The parent reads the end of the stream, and the write after it says what the client takes for a closed pipe: a socket whose
    peer left with data unread answers ECONNRESET first, where a pipe says EPIPE."""
    said = program(r'''
        our_write, our_read, process = spawn("import os, select; select.select([3], [], [], 30); os._exit(7)")
        os.write(our_write, b"a command nobody reads\0")
        process.wait(timeout=30)
        print(repr(os.read(our_read, 64)))
        for _ in range(2):
            try:
                os.write(our_write, b"and the next\0")
                print("written")
            except OSError as error:
                print(connection._is_a_closed_pipe(error))
    ''')
    assert said.split() == ["b''", "True", "True"], said


@posix
def test_the_ends_of_the_command_pipe_block_whatever_the_default_timeout_of_the_program():
    """`socket.setdefaulttimeout` makes every new socket non-blocking: the engine would read EAGAIN as the end of its commands."""
    said = program(r'''
        socket.setdefaulttimeout(1.0)
        our_write, our_read, process = spawn("import os; os.write(4, ('%s %s' % (os.get_blocking(3), os.get_blocking(4))).encode())")
        print(os.get_blocking(our_write), os.get_blocking(our_read), os.read(our_read, 64).decode())
        process.wait(timeout=20)
    ''')
    assert said == "True True True True", said


#: The engine reads its commands up to the NUL or the end of the stream and says how much came and what it was.
DIGEST = """
import hashlib, os
total, digest = 0, hashlib.sha256()
while True:
    chunk = os.read(3, 65536)
    total += len(chunk)
    digest.update(chunk)
    if not chunk or chunk.endswith(bytes(1)):
        break
os.write(4, ('%d %s' % (total, digest.hexdigest())).encode())
"""

LARGE = r'''
    import json
    our_write, our_read, process = spawn(%r)
    writer = connection.Connection.__new__(connection.Connection)
    writer._write_lock, writer._lock, writer._to_browser, writer._error = threading.Lock(), threading.Lock(), our_write, None
    message = {"id": 1, "body": "a" * (90 << 20)}
    data = json.dumps(message).encode() + bytes(1)
    %s
    assert writer._write(message)
    signal.setitimer(signal.ITIMER_REAL, 0)
    os.close(our_write)
    came = os.read(our_read, 200).decode()
    print(came == '%%d %%s' %% (len(data), hashlib.sha256(data).hexdigest()), came.split()[0], len(data))
    process.wait(timeout=30)
'''


@posix
def test_a_message_of_90_mib_reaches_the_engine_whole():
    said = program(LARGE % (DIGEST, ""))
    assert said.startswith("True "), said


def test_a_reset_of_the_socket_is_a_closed_pipe_off_windows_only(monkeypatch):
    reset = ConnectionResetError(connection_module.errno.ECONNRESET, "Connection reset by peer")
    monkeypatch.setattr(connection_module, "_IS_WINDOWS", False)
    assert connection_module._is_a_closed_pipe(reset)
    monkeypatch.setattr(connection_module, "_IS_WINDOWS", True)
    assert not connection_module._is_a_closed_pipe(reset)


def test_a_write_the_system_takes_only_a_part_of_is_finished(monkeypatch):
    """`os.write` returns how much it took: a signal in the middle of a long message leaves the rest to the caller."""
    read, write = os.pipe()
    written = os.write
    monkeypatch.setattr(os, "write", lambda fd, data: written(fd, data[:7] if fd == write else data))
    writer = connection_module.Connection.__new__(connection_module.Connection)
    writer._write_lock, writer._lock, writer._to_browser, writer._error = threading.Lock(), threading.Lock(), write, None
    message = {"id": 1, "body": "a" * 100}
    try:
        assert writer._write(message)
        assert os.read(read, 4096) == json.dumps(message).encode() + b"\0"
    finally:
        os.close(write)
        os.close(read)


@posix
def test_a_message_of_90_mib_reaches_the_engine_whole_while_signals_arrive():
    """The same on a real socket: a signal every millisecond (a program's own handler) cuts the writes short."""
    said = program(LARGE % (DIGEST, "signal.signal(signal.SIGALRM, lambda *a: None); signal.setitimer(signal.ITIMER_REAL, 0.001, 0.001)"))
    assert said.startswith("True "), said
