"""Which real device behind a persona decodes AV1 in hardware, from the makers' matrices.

    python scripts/tables/video_decode.py fetch [--from <folder>] [--update]   check the cells kept
    python scripts/tables/video_decode.py                                      write the table from them

The devices are those of data/machine/win_gfx_devices.json. Each is read in its maker's own document:

* NVIDIA: the NVDEC table of the Video Encode and Decode GPU Support Matrix, the card's row, the AV1 cells;
* Intel: the decode table of the README of Intel's media driver, the "AV1 8bit" row, the column of the platform of the
  device's family (the README names the processors each column covers: TGLx includes ADL and RPL, MTLx includes ARL,
  KBLx includes CFL);
* AMD: the product specifications of the graphics cards, the field `av1Decode`. A card or an APU whose specification
  has no "yes" there is read in the codec list AMD's Linux driver (amdgpu) declares for its video block, which must
  not name AV1: Polaris in vi.c (`cz_video_codecs_decode_array`), Renoir in soc15.c (`rn_video_codecs_decode_array`).

`fetch` keeps the cells, with the sha256 of each document, in sources/video-decode-matrices.json; the table is written
from that file and from the devices, with nothing else. `--from` reads the documents from a folder that holds them
under the names of DOCUMENTS. Once a snapshot is kept, `fetch` fails if a cell differs; `--update` keeps a new one.
"""
from __future__ import annotations

import datetime
import hashlib
import html
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "invisible_core" / "data" / "machine"
DEVICES = DATA / "win_gfx_devices.json"
EXTRACT = Path(__file__).resolve().parent / "sources" / "video-decode-matrices.json"
SCRIPT = "scripts/tables/video_decode.py"
SOURCE = "the makers' video decode matrices, kept in sources/video-decode-matrices.json"
_LINUX = "https://raw.githubusercontent.com/torvalds/linux/master/drivers/gpu/drm/amd/amdgpu/"
DOCUMENTS = {
    "nvidia.html": "https://developer.nvidia.com/video-encode-and-decode-gpu-support-matrix-new",
    "intel.md": "https://raw.githubusercontent.com/intel/media-driver/master/README.md",
    "amd.html": "https://www.amd.com/en/products/specifications/graphics.html",
    "vi.c": _LINUX + "vi.c",
    "soc15.c": _LINUX + "soc15.c",
}
#: The row of each card in the maker's table.
NVIDIA_ROWS = {
    "rtx3060_62101": "GeForce RTX 3060",
    "rtx4060_62101": "GeForce RTX 4060",
    "gtx1650_62101": "GeForce GTX 1650 (all variants)",
    "gtx980_58278": "GeForce GTX 960 Ti / 970 / 980",
    "rtx5080l_61742": "GeForce RTX 5080 Laptop",
    "rtx5070_62101": "GeForce RTX 5070",
    "rtx5060_62101": "GeForce RTX 5060",
    "rtx5060ti_62101": "GeForce RTX 5060 Ti",
}
#: The column of the README's table for each device family, by the family's prefix.
INTEL_COLUMNS = {"gen9-": "KBLx", "gen11-": "ICL", "gen12-tigerlake": "TGLx", "gen12-alderlake": "TGLx",
                 "gen12-raptorlake": "TGLx", "gen12-arl": "MTLx"}
AMD_PRODUCTS = {"rx580_21925": "Radeon RX 580", "rx6600_32015": "AMD Radeon RX 6600",
                "rx7600_32015": "AMD Radeon RX 7600"}
#: The video block of each AMD device that the specifications give no AV1 decoder: (file, its codec array).
AMD_DRIVER = {"rx580_21925": ("vi.c", "cz_video_codecs_decode_array"),
              "renoir_21925": ("soc15.c", "rn_video_codecs_decode_array")}


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.row = []
            self.tables[-1].append(self.row)
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            self.row.append(self.cell)

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None and data.strip():
            self.cell.append(data.strip())


def nvidia(document: str) -> dict:
    """{label: (row, cell, av1)} of the table whose header has the NVDEC generation: the decoder's, not the encoder's."""
    parser = _Tables()
    parser.feed(document)
    tables = [[[" ".join(c) for c in r] for r in t] for t in parser.tables]
    decode = [t for t in tables if t and "NVDEC Generation" in t[0]]
    if not decode:
        raise SystemExit("NVIDIA: no table with the NVDEC generation")
    out = {}
    for label, row in NVIDIA_ROWS.items():
        cells = {tuple(r[-2:]) for t in decode for r in t[1:] if r and r[0] == row}
        if len(cells) != 1 or not set(next(iter(cells))) <= {"YES", "NO"}:
            raise SystemExit(f"NVIDIA: the row {row!r} reads {sorted(cells)}")
        eight, _ = next(iter(cells))
        out[label] = (row, "AV1 8 bit " + eight, eight == "YES")
    return out


def intel(document: str, families: dict) -> dict:
    lines = [[c.strip() for c in line.strip().strip("|").split("|")] for line in document.splitlines()
             if line.startswith("|")]
    out = {}
    for label, family in families.items():
        column = next(c for prefix, c in INTEL_COLUMNS.items() if family.startswith(prefix))
        header = None
        for cells in lines:
            if "TGLx" in cells and "KBLx" in cells:
                header = cells
            elif header and cells[0] == "AV1 8bit":
                break
        else:
            raise SystemExit("Intel: no AV1 row under a header of platforms")
        cell = re.sub(r"<[^>]*>|&nbsp;", " ", cells[header.index(column)]).split()
        if "Full-Feature" in cells[header.index(column)]:
            raise SystemExit("Intel: the header and the row are not aligned")
        out[label] = (f"AV1 8bit, {column}", " ".join(cell), any("D" in c for c in cell))
    return out


def _amd_listed(document: str) -> dict:
    """{product name, without its trademark signs: the value of av1Decode or None}."""
    blobs = [b for b in re.findall(r'="(\{&#34;.*?)"', document, re.S) if "av1Decode" in b]
    if len(blobs) != 1:
        raise SystemExit(f"AMD: {len(blobs)} lists of products")
    out = {}
    for item in json.loads(html.unescape(blobs[0]))["items"]:
        elements = item["elements"]
        name = str(elements["name"].get("value", "")).replace("\u2122", "").replace("\u00ae", "").strip()
        out[name] = elements.get("av1Decode", {}).get("value")
    return out


def _driver_names_av1(document: str, array: str) -> bool:
    found = re.search(re.escape(array) + r"\[\]\s*=\s*\{(.*?)\n\};", document, re.S)
    if not found:
        raise SystemExit(f"AMD: the driver has no {array}")
    return "CODEC_IDX_AV1" in found.group(1)


def amd(documents: dict, labels) -> dict:
    listed = _amd_listed(documents["amd.html"])
    out = {}
    for label in labels:
        product = AMD_PRODUCTS.get(label)
        if product and product not in listed:
            raise SystemExit(f"AMD: no product {product!r}")
        if product and listed[product] == "yes":
            out[label] = (product, "av1Decode yes", True)
            continue
        name, array = AMD_DRIVER[label]
        if _driver_names_av1(documents[name], array):
            raise SystemExit(f"AMD: {array} names AV1 and the specifications give {label} none")
        row = f"{array} of {name}" + (f"; {product}: av1Decode {listed[product] or 'not listed'}" if product else "")
        out[label] = (row, "no AV1 entry", False)
    return out


def devices() -> dict:
    """{label: the device} of every device a persona can declare."""
    by_renderer = json.loads(DEVICES.read_text(encoding="utf-8"))["by_renderer"]
    return {d["label"]: d for rows in by_renderer.values() for d in rows}


def cells(documents: dict) -> dict:
    """{label: {"url", "row", "cell", "av1"}} for every device."""
    by_vendor = {}
    for label, device in devices().items():
        by_vendor.setdefault(device["vendor_id"], {})[label] = device
    read = {}
    for label, got in nvidia(documents["nvidia.html"]).items():
        read[label] = ("nvidia.html", got)
    intel_families = {l: d["family"] for l, d in by_vendor["0x8086"].items()}
    for label, got in intel(documents["intel.md"], intel_families).items():
        read[label] = ("intel.md", got)
    for label, got in amd(documents, by_vendor["0x1002"]).items():
        read[label] = ("amd.html" if got[2] else AMD_DRIVER[label][0], got)
    missing = sorted(set(devices()) - set(read))
    if missing:
        raise SystemExit(f"no matrix row for {missing}")
    return {label: {"url": DOCUMENTS[name], "row": got[0], "cell": got[1], "av1": got[2]}
            for label, (name, got) in sorted(read.items()) if label in devices()}


def fetch(folder: str = "", update: bool = False) -> None:
    raw = {}
    for name, url in DOCUMENTS.items():
        if folder:
            raw[name] = (Path(folder) / name).read_bytes()
        else:
            raw[name] = urllib.request.urlopen(url, timeout=120).read()
    read = cells({name: value.decode("utf-8", errors="replace") for name, value in raw.items()})
    if EXTRACT.exists() and not update:
        kept = json.loads(EXTRACT.read_text(encoding="utf-8"))["devices"]
        differs = sorted(l for l in set(kept) | set(read) if kept.get(l) != read.get(l))
        if differs:
            raise SystemExit(f"the matrices no longer read as kept for {differs}. Add --update to keep a new snapshot.")
        print("the cells kept are the same")
        return
    meta = {"kept on": datetime.date.today().isoformat(), "script": SCRIPT,
            "documents": {DOCUMENTS[name]: hashlib.sha256(value).hexdigest() for name, value in raw.items()}}
    EXTRACT.write_text(json.dumps({"_meta": meta, "devices": read}, indent=1) + "\n", encoding="utf-8",
                       newline="\n")


def write(out: Path) -> None:
    raw = EXTRACT.read_bytes()
    kept = json.loads(raw)["devices"]
    labels = sorted(devices())
    if sorted(kept) != labels:
        raise SystemExit(f"the cells kept are not those of the devices: {sorted(set(kept) ^ set(labels))}")
    table = {"_meta": {"source": SOURCE, "sha256": hashlib.sha256(raw).hexdigest(), "script": SCRIPT},
             "av1": {label: kept[label]["av1"] for label in labels}}
    (out / "video_decode.json").write_text(json.dumps(table, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["fetch"]:
        fetch(args[args.index("--from") + 1] if "--from" in args else "", "--update" in args)
    else:
        write(DATA)
