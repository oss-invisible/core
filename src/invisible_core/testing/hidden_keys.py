"""A tracking key is a secret, and the log and the junit file of a run of a public repository are public.

A suite whose tests hold a key loads this: ``pytest_plugins = ["invisible_core.testing.hidden_keys"]`` in its root
``conftest.py``, or ``from invisible_core.testing.hidden_keys import pytest_no_key_in_a_report`` where a conftest of its
own cannot list plugins. The report of each test is rewritten before anything prints or stores it: what a failed assert
shows, and what the test printed or logged, with every key replaced.
"""
from __future__ import annotations

import re

import pytest

#: A key, or what a shortened repr leaves of one (the dots it puts in the middle are dots of the key's own alphabet), and
#: a signature on its own: a comparison of two strings skips what they begin with, `tk1.` included, and shows the rest.
_A_KEY = re.compile(r"tk1\.[A-Za-z0-9_.\-]{8,}|(?<![A-Za-z0-9_\-])[A-Za-z0-9_\-]{86}(?![A-Za-z0-9_\-])")
HIDDEN = "tk1.<hidden>"


@pytest.hookimpl(specname="pytest_runtest_makereport", wrapper=True)
def pytest_no_key_in_a_report(item, call):
    report = yield
    if report.longrepr is not None and _A_KEY.search(str(report.longrepr)):
        report.longrepr = _A_KEY.sub(HIDDEN, str(report.longrepr))
    report.sections = [(name, _A_KEY.sub(HIDDEN, content)) for name, content in report.sections]
    return report
