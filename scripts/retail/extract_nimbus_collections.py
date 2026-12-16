"""Extract, from the two Remote Settings changesets Nimbus reads, what the choice of the rollouts reads.

Firefox reads the recipes of `nimbus-desktop-experiments` and `nimbus-secure-experiments` (RemoteSettingsExperimentLoader),
checks them one after the other, and each enrollment changes what the next recipe's targeting sees. The choice of the rollouts
a user is enrolled in therefore needs, in the order Firefox checks them, every recipe that can enroll some user. The whole
changesets (more than a megabyte, with the targeting of every recipe Mozilla published, add-ons of third parties included) are
not kept in the repository; this script reads them from files outside it and writes

    captures/nimbus/nimbus-experiments.extract.<date>.json.gz

with:
  * `source`: for each collection the url, the changeset timestamp and the collection's last-modified, the sha256 and the size of
    the file, the pinned source of the loader the order and the collections' rules are read from, and the command that writes
    the extract again;
  * `candidates`: the recipes no reason stops from enrolling any user (nimbus_loader.reason_for_nobody), whole, in the order
    the loader checks them (nimbus_loader.loader_order), and `collection` for each slug;
  * `excluded`: every other slug with its collection and the reason;
  * `addon_ids`: which recipes had a string literal with `@` (an add-on id of a third party) replaced by
    `<addon-id:...>` (nimbus_loader.hide_addon_ids), and the hashes.

Run it on the changesets and their metadata:

    python scripts/retail/extract_nimbus_collections.py --desktop <changeset> --desktop-meta <meta> --secure <changeset> --secure-meta <meta>

The same bytes in, the same extract out.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture_format as cf  # noqa: E402
import nimbus_firefox as ff  # noqa: E402
import nimbus_loader as loader  # noqa: E402
from pin_firefox_source import read_pinned  # noqa: E402

SEAL_FILE = cf.REPO / "src" / "invisible_core" / "seal.json"
FORMAT = "nimbus-extract/2"
META_FIELDS = ("url", "bucket", "collection", "changeset_timestamp", "collection_last_modified", "read_date")


def extract_name(read_date: str) -> str:
    return f"nimbus/nimbus-experiments.extract.{read_date.replace('-', '')}.json.gz"


def read_extract(path: Path) -> Dict[str, Any]:
    return json.loads(gzip.decompress(path.read_bytes()))


def dumps(extract: Dict[str, Any]) -> bytes:
    """The JSON text of the extract (one recipe per line) in a gzip with no name and no time: the same bytes every time."""
    head = {k: v for k, v in extract.items() if k not in ("candidates", "excluded")}
    lines = ["{", *[f'{json.dumps(k)}: {json.dumps(v, ensure_ascii=True, sort_keys=False)},' for k, v in head.items()]]
    lines.append('"candidates": [')
    lines.append(",\n".join(json.dumps(r, ensure_ascii=True, separators=(",", ":")) for r in extract["candidates"]))
    lines.append("],")
    lines.append('"excluded": [')
    lines.append(",\n".join(json.dumps(e, ensure_ascii=True, separators=(",", ":")) for e in extract["excluded"]))
    lines.append("]")
    lines.append("}")
    return gzip.compress(("\n".join(lines) + "\n").encode("ascii"), 9, mtime=0)


def _hide(node: Any, where: str) -> List[str]:
    """Hide the add-on ids in every string of `node` that is JEXL text (in place); an @ that is in no string literal is refused."""
    found: List[str] = []
    items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for key, value in list(items):
        if isinstance(value, str) and "@" in value:
            text, hashes = loader.hide_addon_ids(value)
            if "@" in text:
                raise SystemExit(f"an @ outside a string literal at {where}/{key}")
            node[key] = text
            found += [f"{where}/{key}:{h}" for h in hashes]
        elif isinstance(value, (dict, list)):
            found += _hide(value, f"{where}/{key}")
    return found


def build(collections: List[Dict[str, Any]], version: str, command: str) -> Dict[str, Any]:
    """`collections`: [{"name", "bytes", "meta", "file"}] in the order Firefox reads them."""
    loader_text = read_pinned(version, loader.LOADER).decode("utf-8")
    facts = loader.read_loader(loader_text)
    manifest = ff.Source(version).manifest
    pairs, sources = [], []
    for c in collections:
        sha, meta = hashlib.sha256(c["bytes"]).hexdigest(), c["meta"]
        if sha != meta["sha256"] or len(c["bytes"]) != meta["size"] or meta["collection"] != c["name"]:
            raise SystemExit(f"{c['file']}: its bytes are not the sha256, the size or the collection its metadata names")
        data = json.loads(c["bytes"])
        if data["timestamp"] != meta["changeset_timestamp"]:
            raise SystemExit(f"{c['file']}: its timestamp is not the changeset timestamp its metadata names")
        pairs.append((c["name"], data["changes"]))
        sources.append({**{k: meta[k] for k in META_FIELDS}, "file": c["file"], "sha256": sha, "size": len(c["bytes"]),
                        "record_count": len(data["changes"])})
    ordered, dropped = loader.loader_order(pairs, facts)
    candidates: List[Dict[str, Any]] = []
    collection_of: Dict[str, str] = {}
    excluded = [{"slug": slug, "collection": name, "reason": why} for slug, name, why in dropped]
    hidden: List[Dict[str, Any]] = []
    for name, recipe in ordered:
        why = loader.reason_for_nobody(recipe, manifest)
        if why:
            excluded.append({"slug": recipe["slug"], "collection": name, "reason": why})
            continue
        recipe = json.loads(json.dumps(recipe))
        hashes = _hide(recipe, "")
        if hashes:
            hidden.append({"slug": recipe["slug"], "literals": hashes})
        candidates.append(recipe)
        collection_of[recipe["slug"]] = name
    excluded.sort(key=lambda e: (e["slug"], e["collection"]))
    total = sum(s["record_count"] for s in sources)
    if len(candidates) + len({e["slug"] for e in excluded}) != len({r["slug"] for _, rs in pairs for r in rs}) or total < len(candidates):
        raise SystemExit("a record is in both lists, in neither, or a slug is used in two ways")
    return {
        "format": FORMAT,
        "firefox_version": version,
        "source": {"collections": sources,
                   "loader": {"file": loader.LOADER, "secure_feature_ids": facts["secure_feature_ids"]},
                   "command": command},
        "order": "the order checkRecipe is called in: the collections as listed, each by record id, the recipes of one slug "
                 "once, appId firefox-desktop only, by publishedDate (nimbus_loader.loader_order)",
        "candidate_collections": collection_of,
        "addon_ids": hidden,
        "candidates": candidates,
        "excluded": excluded,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    for n in ("desktop", "secure"):
        parser.add_argument(f"--{n}", type=Path, required=True, help=f"the whole {n} changeset, outside the repository")
        parser.add_argument(f"--{n}-meta", type=Path, required=True, help="its .meta.json")
    parser.add_argument("--out", type=Path, help="default: captures/<extract name> of the read date")
    args = parser.parse_args()
    version = json.loads(SEAL_FILE.read_text(encoding="utf-8"))["upstream_version"]
    cols = []
    for n in ("desktop", "secure"):
        path, meta_path = getattr(args, n), getattr(args, f"{n}_meta")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        cols.append({"name": meta["collection"], "bytes": path.read_bytes(), "meta": meta, "file": path.name, "meta_file": meta_path.name})
    command = ("python scripts/retail/extract_nimbus_collections.py "
               f"--desktop {cols[0]['file']} --desktop-meta {cols[0]['meta_file']} --secure {cols[1]['file']} --secure-meta {cols[1]['meta_file']}")
    extract = build(cols, version, command)
    out = args.out or cf.CAPTURES / extract_name(cols[0]["meta"]["read_date"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(dumps(extract))
    print(f"wrote {out.name}: {len(extract['candidates'])} candidates, {len(extract['excluded'])} excluded")


if __name__ == "__main__":
    main()
