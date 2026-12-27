"""A translation of a profile reads no data file and lists no zone: what it answers from is read when the module is born.

WHY: each translation read the GPU pool and the retail extension lists twice, the GPU devices once, and walked the whole
zone database, about 40% of its time: work a user's launch did again and a sweep over thousands of machines paid every time.
"""
from __future__ import annotations

import zoneinfo
from pathlib import Path

import pytest

from invisible_core import data
from invisible_core._fpforge import generate_profile
from invisible_core.prefs import translate_profile_to_prefs

pytestmark = pytest.mark.unit


def test_a_translation_reads_no_data_file_and_lists_no_zone(monkeypatch):
    profile = generate_profile(1)
    read, listed = [], []
    read_text, zones = Path.read_text, zoneinfo.available_timezones

    def recording(path, *args, **kwargs):
        if data.DATA in path.parents:
            read.append(path.name)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", recording)
    monkeypatch.setattr(zoneinfo, "available_timezones", lambda: listed.append(1) or zones())
    translate_profile_to_prefs(profile, locale="en-US", timezone="America/New_York")
    assert (read, listed) == ([], [])
