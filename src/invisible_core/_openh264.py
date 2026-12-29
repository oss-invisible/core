"""The H.264 plugin of the profile: Cisco's OpenH264, on the machine before the browser starts.

A retail Firefox downloads `gmp-gmpopenh264` some seconds after the first start of a profile and keeps it in the profile. A session on a new profile is
always inside those seconds: a page that offers H.264 there negotiates a codec that sends no frame until the plugin lands. So the core has the plugin on
the machine and places it in the profile before the launch, the way Firefox itself records an install:

* WHAT AND FROM WHERE is the catalogue inside the engine that is about to run (`toolkit/content/gmp-sources/openh264.json`: address, size, sha512 per
  platform), so the plugin is the one that engine would fetch. The core holds no list of its own.
* FROM CISCO, ON THE USER'S MACHINE: the binary is never part of what the core or the engine publishes.
  OpenH264 Video Codec provided by Cisco Systems, Inc.
* IN THE PROFILE: the files under `gmp-gmpopenh264/<version>/` and the prefs `media.gmp-gmpopenh264.version`, `.hashValue` and `.lastUpdate`. Without
  version and hash Firefox takes the plugin for absent and downloads it again (GMPInstallManager.sys.mjs). Its own update check runs as usual.
* NEVER a failed launch and never a failed install. When the download does not work, a plugin Firefox installed by itself in a session (by the session's
  road) is kept for the next ones (`keep_plugin`); with neither, the profile is as a retail one that has just been made.
* SWITCHED OFF with Firefox's own prefs (`media.gmp-gmpopenh264.enabled`, `media.gmp-provider.enabled`): nothing is asked and nothing is placed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, Mapping, NamedTuple, Optional, Tuple

from . import _cached_asset, download

PLUGIN = "gmp-gmpopenh264"
CATALOGUE = "chrome/toolkit/content/global/gmp-sources/openh264.json"
VERSION_PREF = "media.gmp-gmpopenh264.version"
HASH_PREF = "media.gmp-gmpopenh264.hashValue"
DATE_PREF = "media.gmp-gmpopenh264.lastUpdate"
SWITCHES = ("media.gmp-gmpopenh264.enabled", "media.gmp-provider.enabled")
INFO_NAME = "gmpopenh264.info"
MANIFEST_NAME = "manifest.json"
#: After a download that did not work, no launch of the machine tries again for this long.
RETRY_AFTER_S = 3600
#: (connect, read) seconds of one request, and how many times a failure that says "ask again" is asked again.
TIMEOUT = (10, 30)
ATTEMPTS = 2
#: How long a launch waits for another process that is downloading the plugin.
LOCK_WAIT_S = 60.0


class _Wanted(NamedTuple):
    platform: str
    version: str
    url: str
    size: int
    sha512: str


def _note(message: str) -> None:
    print("OpenH264: %s" % message, file=sys.stderr, flush=True)


def _get(url: str, limit: int) -> bytes:
    """The bytes at `url`, at most `limit` of them. The one seam of this module to the network."""
    from . import _trust

    with _trust.get(url, timeout=TIMEOUT, stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(1 << 16):
            data += chunk
            if len(data) > limit:
                break
    return bytes(data)


def _platform_of(binary: Path) -> Optional[str]:
    """The catalogue's platform of an executable or a library, read from its header (ELF or PE): the engine that runs decides, not the host."""
    with open(binary, "rb") as f:
        head = f.read(64)
        if head[:4] == b"\x7fELF" and len(head) >= 20:
            return {62: "Linux_x86_64-gcc3", 183: "Linux_aarch64-gcc3"}.get(int.from_bytes(head[18:20], "little"))
        if head[:2] == b"MZ" and len(head) == 64:
            f.seek(int.from_bytes(head[60:64], "little"))
            pe = f.read(6)
            if pe[:4] == b"PE\0\0":
                return {0x8664: "WINNT_x86_64-msvc", 0xAA64: "WINNT_aarch64-msvc-aarch64"}.get(int.from_bytes(pe[4:6], "little"))
    return None


def _library_of(platform: str) -> str:
    return "gmpopenh264.dll" if platform.startswith("WINNT") else "libgmpopenh264.so"


def _catalogue_of(root: Path) -> Optional[bytes]:
    """The catalogue of the engine at `root`: packed in `omni.ja`, or loose under the tree."""
    omni = root / "omni.ja"
    if omni.exists():
        from .jar import open_jar

        jar = open_jar(omni)
        if CATALOGUE in jar.names():
            return jar.read(CATALOGUE)
    loose = root / CATALOGUE
    return loose.read_bytes() if loose.is_file() else None


def _wanted_by(engine: Path) -> Optional[_Wanted]:
    platform = _platform_of(engine)
    raw = _catalogue_of(engine.parent) if platform else None
    if raw is None:
        return None
    catalogue = json.loads(raw)
    vendor = catalogue["vendors"][PLUGIN]
    entry = vendor["platforms"].get(platform)
    if entry and "alias" in entry:
        entry = vendor["platforms"].get(entry["alias"])
    if not entry or str(catalogue["hashFunction"]).lower() != "sha512":
        return None
    return _Wanted(platform, vendor["version"], entry["fileUrl"], int(entry["filesize"]), entry["hashValue"].lower())


def _parts(version: str) -> Tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", version))


def _root() -> Path:
    return _cached_asset.writable_root(download.state_dir("openh264"))


def _entry_dir(platform: str, version: str, sha512: str) -> Path:
    return _root() / platform / ("%s-%s" % (version, sha512[:16]))


def _manifest(entry: Path) -> Optional[dict]:
    """The manifest of a cached plugin whose files are all there, or None."""
    try:
        manifest = json.loads((entry / MANIFEST_NAME).read_text(encoding="utf-8"))
        if all((entry / name).is_file() for name in manifest["files"]):
            return manifest
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def _cached(wanted: _Wanted) -> Optional[Path]:
    """The newest cached plugin this engine can use: a newer version than its catalogue's (a session's Firefox installed it), or exactly its catalogue's."""
    usable = []
    for entry in (_root() / wanted.platform).glob("*-*"):
        manifest = _manifest(entry)
        if manifest is None:
            continue
        version = _parts(str(manifest.get("version", "")))
        if version > _parts(wanted.version) or manifest.get("hash") == wanted.sha512:
            usable.append((version, entry))
    return max(usable)[1] if usable else None


def _keep(platform: str, version: str, sha512: str, files: Mapping[str, bytes]) -> Path:
    """Write a plugin in the cache: the entry appears complete or not at all."""
    dst = _entry_dir(platform, version, sha512)
    if _manifest(dst) is not None:
        return dst
    staging = _cached_asset.new_staging(dst.parent, ".staging-")
    try:
        for name, data in files.items():
            (staging / name).write_bytes(data)
        manifest = {"version": version, "hash": sha512, "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
        (staging / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
        _cached_asset.put_in_place(staging, dst, lambda d: _manifest(d) is not None)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return dst


def _download(wanted: _Wanted) -> Path:
    data = download._with_retries(lambda: _get(wanted.url, wanted.size), "OpenH264 from Cisco", attempts=ATTEMPTS)
    if len(data) != wanted.size or hashlib.sha512(data).hexdigest() != wanted.sha512:
        raise ValueError("what %s gave is not the file the engine names (size or sha512 differ); nothing of it is kept" % wanted.url)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        files = {name: zf.read(name) for name in zf.namelist() if name not in ("", ".", "..") and "/" not in name and "\\" not in name and ":" not in name}
    missing = {_library_of(wanted.platform), INFO_NAME} - set(files)
    if missing:
        raise ValueError("the archive of %s holds no %s" % (wanted.url, ", ".join(sorted(missing))))
    return _keep(wanted.platform, wanted.version, wanted.sha512, files)


def _fetched(wanted: _Wanted) -> Optional[Path]:
    """The cached plugin, downloaded first if there is none; None when it cannot be had now."""
    have = _cached(wanted)
    if have is not None:
        return have
    failures = _root() / wanted.platform
    if not _cached_asset.state_is_due(failures, RETRY_AFTER_S):
        return None
    with _cached_asset.machine_lock(failures, LOCK_WAIT_S) as locked:
        have = _cached(wanted)
        if have is not None or locked is False or not _cached_asset.state_is_due(failures, RETRY_AFTER_S):
            return have
        try:
            return _download(wanted)
        except Exception as exc:
            _cached_asset.record_check(failures)       # here the time of a download that FAILED
            _note("the H.264 plugin could not be fetched (%s); the browser gets it by itself some seconds after it starts, as a retail one with a "
                  "new profile does" % (exc,))
            return None


def ensure_openh264(engine: "str | os.PathLike[str]") -> Optional[Path]:
    """The plugin this engine wants, on the machine: its cache directory, or None (no catalogue, or it cannot be had). Never raises."""
    try:
        wanted = _wanted_by(Path(engine))
        return _fetched(wanted) if wanted is not None else None
    except Exception as exc:
        _note("the H.264 plugin is left to the browser (%s)" % (exc,))
        return None


def _profile_prefs(profile: Path) -> Dict[str, Any]:
    """The prefs of the plugin that Firefox wrote in the profile's `prefs.js`."""
    found: Dict[str, Any] = {}
    try:
        text = (profile / "prefs.js").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return found
    for name, value in re.findall(r'^user_pref\("([^"]+)",\s*(.*)\);\s*$', text, re.MULTILINE):
        if name in (VERSION_PREF, HASH_PREF) + SWITCHES:
            try:
                found[name] = json.loads(value)
            except ValueError:
                continue
    return found


def place_plugin(profile_dir: "str | os.PathLike[str]", prefs: Mapping[str, Any], *,
                 engine: "Optional[str | os.PathLike[str]]") -> Dict[str, Any]:
    """Copy the plugin in the profile and answer the prefs that record it, for the launch to write; `{}` when nothing is to be written. Never raises.

    Nothing is done when the launch names no engine, when the plugin is switched off, and when the launch or the profile already says which version
    it has: that plugin is Firefox's to update."""
    try:
        profile = Path(profile_dir)
        have = _profile_prefs(profile)
        if engine is None or VERSION_PREF in prefs or VERSION_PREF in have:
            return {}
        if any(prefs.get(name, have.get(name)) is False for name in SWITCHES):
            return {}
        wanted = _wanted_by(Path(engine))
        if wanted is None:
            return {}
        for _ in range(2):                             # once more when the cached copy turns out to have changed
            entry = _fetched(wanted)
            if entry is None:
                return {}
            manifest = _manifest(entry) or {"files": {}}
            files = {name: (entry / name).read_bytes() for name in manifest["files"]}
            if files and all(hashlib.sha256(data).hexdigest() == manifest["files"][name] for name, data in files.items()):
                break
            shutil.rmtree(entry, ignore_errors=True)
        else:
            return {}
        target = profile / PLUGIN / manifest["version"]
        target.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (target / name).write_bytes(data)          # a copy, never a link: the browser owns the files of its profile
        return {VERSION_PREF: manifest["version"], HASH_PREF: manifest["hash"], DATE_PREF: int(time.time())}
    except Exception as exc:
        _note("the H.264 plugin was not placed in the profile (%s)" % (exc,))
        return {}


def keep_plugin(profile_dir: "str | os.PathLike[str]") -> None:
    """Keep for the next sessions a plugin that Firefox installed by itself in this profile: what `prefs.js` records as installed. Never raises."""
    try:
        profile = Path(profile_dir)
        have = _profile_prefs(profile)
        version, sha512 = str(have.get(VERSION_PREF, "")), str(have.get(HASH_PREF, "")).lower()
        if not re.fullmatch(r"\d+(\.\d+)*", version) or not re.fullmatch(r"[0-9a-f]{128}", sha512):
            return
        installed = profile / PLUGIN / version
        files = {p.name: p.read_bytes() for p in installed.iterdir() if p.is_file() and p.name != MANIFEST_NAME}
        library = next((name for name in ("gmpopenh264.dll", "libgmpopenh264.so") if name in files), None)
        platform = _platform_of(installed / library) if library and INFO_NAME in files else None
        if platform:
            _keep(platform, version, sha512, files)
    except Exception:
        pass                                            # a session is closing: there is nothing to tell and nobody to tell it to
