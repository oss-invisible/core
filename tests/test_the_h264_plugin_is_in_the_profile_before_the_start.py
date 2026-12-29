"""The H.264 plugin is in the profile before the browser starts (F553).

A retail Firefox downloads Cisco's OpenH264 plugin once per profile, some seconds after its first start, and keeps it. A session on a new profile is
always inside those seconds: a page that offers H.264 there negotiates a codec that sends no frame until the plugin lands. So the core has the plugin on
the machine before the launch and places it in the profile, with the three prefs Firefox writes when it installs it itself:

* the address, the size and the sha512 come from the catalogue inside the engine that is about to run
  (`toolkit/content/gmp-sources/openh264.json`), never from a list of the core's;
* bytes that do not match are refused, and nothing of them is kept;
* when the download does not work, a plugin that Firefox itself installed in a session is kept for the next ones; with neither, the launch goes on as
  a retail one with a new profile, and nothing fails;
* a profile that already has the plugin is not touched, and neither is one where the user switched it off.
"""
from __future__ import annotations

import hashlib
import io
import json
import struct
import sys
import zipfile
from pathlib import Path

import pytest
import responses

from invisible_core import _trust, download, launch
from invisible_core.juggler import SessionFiles

pytestmark = pytest.mark.unit

#: The road itself, for the one test whose downloads are answered below it.
THE_ROAD = _trust.get

VERSION = "2.6.0"
CATALOGUE = "chrome/toolkit/content/global/gmp-sources/openh264.json"
#: The header of each executable the engine is shipped as, the catalogue's platform it means, and the plugin's library name there.
ENGINES = {
    "windows": (b"MZ" + bytes(58) + struct.pack("<I", 64) + b"PE\0\0" + struct.pack("<H", 0x8664) + bytes(64),
                "firefox.exe", "WINNT_x86_64-msvc", "gmpopenh264.dll"),
    "linux": (b"\x7fELF\x02\x01\x01" + bytes(11) + struct.pack("<H", 62) + bytes(64),
              "firefox", "Linux_x86_64-gcc3", "libgmpopenh264.so"),
    "linux-arm": (b"\x7fELF\x02\x01\x01" + bytes(11) + struct.pack("<H", 183) + bytes(64),
                  "firefox", "Linux_aarch64-gcc3", "libgmpopenh264.so"),
}


def library_of(kind: str) -> bytes:
    """A plugin library as far as the core reads one: a real header of its platform (PE or ELF)."""
    return ENGINES[kind][0] + b"the library"


def plugin_zip(kind: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr(ENGINES[kind][3], library_of(kind))
        zf.writestr("gmpopenh264.info", b"Name: gmpopenh264\nVersion: 2.6.0\n")
    return out.getvalue()


def catalogue(payloads: dict) -> bytes:
    platforms = {key: {"fileUrl": "https://plugins.invalid/%s.zip" % key, "filesize": len(data),
                       "hashValue": hashlib.sha512(data).hexdigest()} for key, data in payloads.items()}
    platforms["WINNT_x86_64-msvc-x64"] = {"alias": "WINNT_x86_64-msvc"}
    return json.dumps({"hashFunction": "sha512", "name": "OpenH264",
                       "vendors": {"gmp-gmpopenh264": {"platforms": platforms, "version": VERSION}}}).encode()


def build_engine(root: Path, kind: str, *, loose: bool = False, with_catalogue: bool = True) -> "tuple[Path, bytes]":
    """An engine tree with its catalogue, packed (omni.ja) or loose, and the plugin archive that catalogue names."""
    header, exe, key, _ = ENGINES[kind]
    root.mkdir(parents=True, exist_ok=True)
    (root / exe).write_bytes(header)
    data = plugin_zip(kind)
    if with_catalogue:
        if loose:
            path = root / CATALOGUE
            path.parent.mkdir(parents=True)
            path.write_bytes(catalogue({key: data}))
        else:
            with zipfile.ZipFile(root / "omni.ja", "w") as zf:
                zf.writestr(CATALOGUE, catalogue({key: data}))
    return root / exe, data


class Answer:
    """A response as far as the core reads a streamed one."""

    def __init__(self, data: bytes):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, size: int):
        return (self.data[i:i + size] for i in range(0, len(self.data), size))


class Network:
    """The one road of the core to the network (`_trust.get`): what was asked, and what is answered."""

    def __init__(self):
        self.asked: list = []
        self.answers: dict = {}
        self.error = None

    def get(self, url: str, **kwargs) -> Answer:
        self.asked.append(url)
        if self.error is not None:
            raise self.error
        return Answer(self.answers[url])


@pytest.fixture
def net(monkeypatch, tmp_path):
    monkeypatch.setenv("INVISIBLE_PLAYWRIGHT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv(download.ENGINE_DIR_ENV, raising=False)
    monkeypatch.setattr(download, "_SLEEP", lambda _s: None)
    network = Network()
    monkeypatch.setattr(_trust, "get", network.get)
    return network


def serve(net: Network, kind: str, data: bytes) -> str:
    url = "https://plugins.invalid/%s.zip" % ENGINES[kind][2]
    net.answers[url] = data
    return url


def prefs_of(profile: Path) -> dict:
    out = {}
    for line in (profile / "user.js").read_text(encoding="utf-8").splitlines():
        name, _, value = line[len('user_pref('):-len(");")].partition(", ")
        out[json.loads(name)] = json.loads(value)
    return out


def start(profile: Path, engine: Path, prefs: "dict | None" = None) -> dict:
    """What a launch writes in its profile before the browser starts."""
    launch.write_user_js(profile, dict(prefs or {}), engine=engine)
    return prefs_of(profile)


def files_of(profile: Path) -> list:
    root = profile / "gmp-gmpopenh264"
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()) if root.exists() else []


@pytest.mark.parametrize("kind,loose", [("windows", False), ("linux", True), ("linux", False), ("linux-arm", True)])
def test_a_new_profile_has_the_plugin_and_firefox_s_prefs_before_the_start(net, tmp_path, kind, loose):
    engine, data = build_engine(tmp_path / "engine", kind, loose=loose)
    url = serve(net, kind, data)

    prefs = start(tmp_path / "one", engine)

    library = ENGINES[kind][3]
    assert files_of(tmp_path / "one") == sorted([VERSION + "/gmpopenh264.info", VERSION + "/" + library])
    assert (tmp_path / "one" / "gmp-gmpopenh264" / VERSION / library).read_bytes() == library_of(kind)
    assert prefs["media.gmp-gmpopenh264.version"] == VERSION
    assert prefs["media.gmp-gmpopenh264.hashValue"] == hashlib.sha512(data).hexdigest()
    assert isinstance(prefs["media.gmp-gmpopenh264.lastUpdate"], int) and prefs["media.gmp-gmpopenh264.lastUpdate"] > 0
    assert "media.gmp-manager.lastCheck" not in prefs, "Mozilla's own update check must run as usual"
    assert net.asked == [url]

    again = start(tmp_path / "two", engine)
    assert files_of(tmp_path / "two") == files_of(tmp_path / "one")
    assert again["media.gmp-gmpopenh264.hashValue"] == prefs["media.gmp-gmpopenh264.hashValue"]
    assert net.asked == [url], "a plugin on the machine is not asked for again"


@pytest.mark.parametrize("wrong", [b"short", None], ids=["another size", "another content"])
def test_bytes_that_are_not_the_catalogue_s_are_refused(net, tmp_path, wrong, capsys):
    engine, data = build_engine(tmp_path / "engine", "windows")
    serve(net, "windows", wrong if wrong is not None else data[:-1] + bytes([data[-1] ^ 1]))

    prefs = start(tmp_path / "one", engine)

    assert files_of(tmp_path / "one") == []
    assert not [name for name in prefs if name.startswith("media.gmp-gmpopenh264.")]
    assert not list((tmp_path / "cache" / "openh264").rglob("*.dll"))
    assert "OpenH264" in capsys.readouterr().err
    asked = len(net.asked)

    start(tmp_path / "two", engine)
    assert len(net.asked) == asked, "a download that just failed is not tried again at every launch"


def test_a_launch_goes_on_when_the_address_does_not_answer(net, tmp_path):
    import requests

    engine, _ = build_engine(tmp_path / "engine", "windows")
    net.error = requests.ConnectionError("no road")

    prefs = start(tmp_path / "one", engine, {"a.pref": True})

    assert prefs["a.pref"] is True
    assert files_of(tmp_path / "one") == []


@pytest.mark.parametrize("name", ["media.gmp-gmpopenh264.enabled", "media.gmp-provider.enabled"])
def test_a_plugin_switched_off_is_neither_asked_for_nor_placed(net, tmp_path, name):
    engine, data = build_engine(tmp_path / "engine", "windows")
    serve(net, "windows", data)

    prefs = start(tmp_path / "launch", engine, {name: False})
    assert files_of(tmp_path / "launch") == [] and net.asked == []
    assert "media.gmp-gmpopenh264.version" not in prefs

    # switched off by a person inside a profile that is kept: Firefox says it in prefs.js
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "prefs.js").write_text('user_pref("%s", false);\n' % name, encoding="utf-8")
    start(kept, engine)
    assert files_of(kept) == [] and net.asked == []


def test_a_profile_that_has_the_plugin_is_not_touched(net, tmp_path):
    engine, data = build_engine(tmp_path / "engine", "windows")
    serve(net, "windows", data)
    profile = tmp_path / "kept"
    profile.mkdir()
    (profile / "prefs.js").write_text('user_pref("media.gmp-gmpopenh264.version", "2.5.9");\n', encoding="utf-8")

    prefs = start(profile, engine)

    assert files_of(profile) == []
    assert "media.gmp-gmpopenh264.version" not in prefs, "user.js would take the plugin Firefox has away from it"


def test_a_plugin_firefox_installed_in_a_session_serves_the_next_ones(net, tmp_path):
    import requests

    engine, data = build_engine(tmp_path / "engine", "windows")
    net.error = requests.ConnectionError("the direct road is closed")
    files = SessionFiles(env={})
    start(Path(files.profile), engine)

    # Firefox downloads it itself, on the session's road, and records it as it does
    installed = Path(files.profile) / "gmp-gmpopenh264" / VERSION
    installed.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        zf.extractall(installed)
    (Path(files.profile) / "prefs.js").write_text(
        'user_pref("media.gmp-gmpopenh264.hashValue", "%s");\nuser_pref("media.gmp-gmpopenh264.version", "%s");\n'
        % (hashlib.sha512(data).hexdigest(), VERSION), encoding="utf-8")
    files.remove()
    assert not Path(files.profile).exists()
    asked = len(net.asked)

    prefs = start(tmp_path / "next", engine)

    assert files_of(tmp_path / "next") == sorted([VERSION + "/gmpopenh264.info", VERSION + "/gmpopenh264.dll"])
    assert prefs["media.gmp-gmpopenh264.version"] == VERSION
    assert len(net.asked) == asked


def test_a_cached_file_that_changed_is_not_placed(net, tmp_path):
    engine, data = build_engine(tmp_path / "engine", "windows")
    serve(net, "windows", data)
    start(tmp_path / "one", engine)
    [library] = (tmp_path / "cache" / "openh264").rglob("*.dll")
    library.write_bytes(b"something else")

    start(tmp_path / "two", engine)

    assert (tmp_path / "two" / "gmp-gmpopenh264" / VERSION / "gmpopenh264.dll").read_bytes() == library_of("windows")
    assert len(net.asked) == 2, "the copy that changed is thrown away and fetched again"


@pytest.mark.parametrize("engine_kind", ["no catalogue", "no engine file"])
def test_an_engine_without_a_catalogue_is_left_to_firefox(net, tmp_path, engine_kind):
    if engine_kind == "no catalogue":
        engine, _ = build_engine(tmp_path / "engine", "windows", with_catalogue=False)
    else:
        engine = tmp_path / "nowhere" / "firefox.exe"

    start(tmp_path / "one", engine)

    assert net.asked == [] and files_of(tmp_path / "one") == []


def test_an_engine_that_is_downloaded_brings_its_plugin(net, tmp_path, monkeypatch):
    """The plugin is fetched with the engine, so the first launch of an install does not wait for it; a warm engine asks for nothing."""
    from test_seal_download import RELEASE_URL_TEMPLATE, publish

    from invisible_core import _openh264

    monkeypatch.setattr(_trust, "get", THE_ROAD)  # the engine's download is answered by `responses`, under that road
    monkeypatch.delenv("STEALTHFOX_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(download, "release_asset_urls", lambda owner, repo, tag, name, direct: [direct])
    plat = "win32" if sys.platform == "win32" else "linux"
    monkeypatch.setattr(sys, "platform", plat)
    seal, name, archive, _ = publish(tmp_path, plat)
    brought: list = []
    monkeypatch.setattr(_openh264, "ensure_openh264", lambda engine: brought.append(Path(engine)))

    with responses.RequestsMock() as server:
        server.add(responses.GET, RELEASE_URL_TEMPLATE.format(tag=seal.tag, asset=name), body=archive, status=200)
        entry = download.ensure_binary(seal=seal)
        assert brought == [entry]
        assert download.ensure_binary(seal=seal) == entry

    assert brought == [entry]
