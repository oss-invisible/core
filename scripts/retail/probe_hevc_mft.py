"""Study: which Media Foundation transforms of this Windows decode HEVC, asked as Firefox asks (WMFDecoderModule, MFTDecoder::Create).

    python scripts/retail/probe_hevc_mft.py --out FILE [--unregister]

MFTEnumEx on MFT_CATEGORY_VIDEO_DECODER with input MFVideoFormat_HEVC and output NV12, flag MFT_ENUM_FLAG_SORTANDFILTER, and
again with every flag set. For each transform: friendly name, CLSID and the DLL its CLSID is registered to. With --unregister each
transform found is taken off this machine with MFTUnregister and the question is asked again. Windows only; run as administrator
to unregister.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import winreg
from ctypes import wintypes
from pathlib import Path


class GUID(ctypes.Structure):
    _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

    def __str__(self) -> str:
        d4 = bytes(self.d4)
        return "{%08x-%04x-%04x-%s-%s}" % (self.d1, self.d2, self.d3, d4[:2].hex(), d4[2:].hex())


ole32 = ctypes.WinDLL("ole32")
mfplat = ctypes.WinDLL("mfplat")


def guid(text: str) -> GUID:
    value = GUID()
    assert ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(value)) == 0, text
    return value


class TypeInfo(ctypes.Structure):
    _fields_ = [("major", GUID), ("sub", GUID)]


VIDEO_DECODER = "{d6c02d4b-6833-45b4-971a-05a4b04bab91}"
VIDEO = "{73646976-0000-0010-8000-00aa00389b71}"
HEVC = "{43564548-0000-0010-8000-00aa00389b71}"
NV12 = "{3231564e-0000-0010-8000-00aa00389b71}"
FRIENDLY_NAME = "{314ffbae-5b41-4c95-9c19-4e7d586face3}"
TRANSFORM_CLSID = "{6821c42b-65a4-4e82-99bc-9a88205ecd0c}"

mfplat.MFTEnumEx.argtypes = [GUID, wintypes.UINT, ctypes.POINTER(TypeInfo), ctypes.POINTER(TypeInfo),
                             ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)), ctypes.POINTER(wintypes.UINT)]
mfplat.MFTUnregister.argtypes = [GUID]


def method(obj: int, slot: int, *argtypes):
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[slot])


def registered_dll(clsid: str) -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Classes\CLSID\%s\InprocServer32" % clsid) as key:
            return winreg.QueryValueEx(key, "")[0]
    except OSError:
        return None


def enumerate_hevc(flags: int) -> dict:
    output = TypeInfo(guid(VIDEO), guid(NV12))
    wanted = TypeInfo(guid(VIDEO), guid(HEVC))
    found = ctypes.POINTER(ctypes.c_void_p)()
    count = wintypes.UINT(0)
    result = mfplat.MFTEnumEx(guid(VIDEO_DECODER), flags, ctypes.byref(wanted), ctypes.byref(output), ctypes.byref(found), ctypes.byref(count))
    transforms = []
    for index in range(count.value):
        activate = found[index]
        entry = {}
        name, length = ctypes.c_wchar_p(), wintypes.UINT(0)
        key = guid(FRIENDLY_NAME)
        # IMFAttributes: GetGUID is slot 10, GetAllocatedString slot 13
        if method(activate, 13, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(activate, ctypes.byref(key), ctypes.byref(name), ctypes.byref(length)) == 0:
            entry["name"] = name.value
        value, key = GUID(), guid(TRANSFORM_CLSID)
        if method(activate, 10, ctypes.c_void_p, ctypes.c_void_p)(activate, ctypes.byref(key), ctypes.byref(value)) == 0:
            entry["clsid"] = str(value)
            entry["dll"] = registered_dll(str(value))
        method(activate, 2)(activate)
        transforms.append(entry)
    return {"flags": flags, "hresult": "0x%08x" % (result & 0xFFFFFFFF), "transforms": transforms}


def ask() -> dict:
    return {"as_firefox": enumerate_hevc(0x40), "every_flag": enumerate_hevc(0x7F)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--unregister", action="store_true")
    args = ap.parse_args()
    ole32.CoInitializeEx(None, 0)
    assert mfplat.MFStartup(0x00020070, 0) == 0, "MFStartup failed"
    out = {"found": ask()}
    if args.unregister:
        clsids = sorted({t["clsid"] for r in out["found"].values() for t in r["transforms"] if "clsid" in t})
        out["unregister"] = {c: "0x%08x" % (mfplat.MFTUnregister(guid(c)) & 0xFFFFFFFF) for c in clsids}
        out["after_unregister"] = ask()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
