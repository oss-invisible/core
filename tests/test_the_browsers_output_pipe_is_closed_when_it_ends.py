"""The pipe of the browser's output is closed once it has been read to its end.

It was never closed: one pipe per launch stayed open in the process that launched.
"""
from __future__ import annotations

import os

import pytest

from invisible_core.juggler.connection import ProcessOutput


def test_the_read_end_is_closed_after_the_output_ends():
    read_end, write_end = os.pipe()
    output = ProcessOutput(os.fdopen(read_end, "rb"))
    os.write(write_end, b"last words\n")
    os.close(write_end)
    output.settle()
    with pytest.raises(OSError):
        os.fstat(read_end)
    assert output.tail() == ["last words"]
