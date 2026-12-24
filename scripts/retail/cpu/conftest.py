import os

import pytest


@pytest.fixture
def firefox_binary():
    return os.environ["INVPW_BINARY_PATH"]
