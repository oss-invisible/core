"""The regional formats a Windows PC has, read from Windows.

    python scripts/retail/windows_regional_formats.py --out FILE

``EnumSystemLocalesEx`` names every locale a user can pick as a regional format (``LOCALE_SPECIFICDATA``) and every language
without a region (``LOCALE_NEUTRALDATA``); ``ResolveLocaleName`` answers, for a language written without a region, the locale
Windows gives it. The build of the Windows and the sha256 of its ``locale.nls``, the file both calls read, go with the answers.
``scripts/gen_windows_regional_formats.py`` writes the core's table from them. Run it on a retail Windows 11; it reads only.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import itertools
import json
import os
import string
import sys
from ctypes import wintypes
from pathlib import Path

LOCALE_SPECIFICDATA = 0x20
LOCALE_NEUTRALDATA = 0x10
LOCALE_NAME_MAX_LENGTH = 85


def enumerate_locales(kernel32, flags: int) -> "list[str]":
    names: "list[str]" = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPARAM)

    def collect(name, _flags, _param):
        names.append(name)
        return True

    if not kernel32.EnumSystemLocalesEx(callback_type(collect), flags, 0, None):
        raise ctypes.WinError(ctypes.get_last_error())
    return sorted(n for n in names if n)


def resolve(kernel32, name: str) -> str:
    buffer = ctypes.create_unicode_buffer(LOCALE_NAME_MAX_LENGTH)
    # 0 is a failure, 1 is the empty name: Windows has no locale for the name.
    return buffer.value if kernel32.ResolveLocaleName(name, buffer, LOCALE_NAME_MAX_LENGTH) > 1 else ""


def windows_build() -> str:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
        build = winreg.QueryValueEx(key, "CurrentBuildNumber")[0]
        ubr = winreg.QueryValueEx(key, "UBR")[0]
    return f"10.0.{build}.{ubr}"


def capture() -> dict:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    formats = enumerate_locales(kernel32, LOCALE_SPECIFICDATA)
    # Every language Windows names without a region, and every other two and three letter code it answers a locale for.
    codes = ("".join(letters) for length in (2, 3) for letters in itertools.product(string.ascii_lowercase, repeat=length))
    languages = {name: resolve(kernel32, name)
                 for name in sorted(set(enumerate_locales(kernel32, LOCALE_NEUTRALDATA)) | set(codes))}
    nls = Path(os.environ["SystemRoot"], "System32", "locale.nls").read_bytes()
    return {"_meta": {"source": "EnumSystemLocalesEx and ResolveLocaleName of Windows 11 "
                                "(scripts/retail/windows_regional_formats.py)",
                      "build": windows_build(), "locale_nls_sha256": hashlib.sha256(nls).hexdigest()},
            "formats": formats, "languages": {name: answer for name, answer in languages.items() if answer}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("this reads Windows: run it on a Windows 11")
    args.out.write_text(json.dumps(capture(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
