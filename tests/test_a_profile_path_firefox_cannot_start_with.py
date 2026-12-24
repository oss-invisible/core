"""On Windows Firefox exits with code 1, two seconds in and with no reason, when the full path of its profile folder
is longer than 208 characters (retail 159.0 and this engine alike, builds 20348 and 26100). The launch refuses such a
folder before any process exists and says the limit and the path."""
import os

import pytest

from invisible_core.juggler import connection

_ROAD = ("Browser.setNoBrowserProxy", {"road": {}})


class _Spawned(Exception):
    pass


@pytest.fixture
def spawned(monkeypatch):
    def spawn(*_args, **_kwargs):
        raise _Spawned

    monkeypatch.setattr(connection, "_spawn_windows", spawn)
    monkeypatch.setattr(connection, "_spawn_posix", spawn)


def _a_folder_of(length, tmp_path):
    base = os.path.abspath(str(tmp_path))
    return base + os.sep + "p" * (length - len(base) - 1)


def _launch(folder):
    connection.launch("firefox", folder, proxy_command=_ROAD)


def test_a_path_past_the_limit_is_refused_before_any_process(spawned, monkeypatch, tmp_path):
    monkeypatch.setattr(connection, "_IS_WINDOWS", True)
    folder = _a_folder_of(209, tmp_path)
    with pytest.raises(ValueError) as refused:
        _launch(folder)
    assert "longer than 208 characters; this one is 209" in str(refused.value)
    assert folder in str(refused.value)


def test_a_path_at_the_limit_is_launched(spawned, monkeypatch, tmp_path):
    monkeypatch.setattr(connection, "_IS_WINDOWS", True)
    with pytest.raises(_Spawned):
        _launch(_a_folder_of(208, tmp_path))


def test_a_character_outside_the_bmp_counts_as_two(spawned, monkeypatch, tmp_path):
    monkeypatch.setattr(connection, "_IS_WINDOWS", True)
    with pytest.raises(ValueError):
        _launch(_a_folder_of(207, tmp_path) + "\U0001f600")


def test_linux_has_no_such_limit(spawned, monkeypatch, tmp_path):
    monkeypatch.setattr(connection, "_IS_WINDOWS", False)
    with pytest.raises(_Spawned):
        _launch(_a_folder_of(300, tmp_path))
