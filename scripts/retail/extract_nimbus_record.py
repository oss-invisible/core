"""Extract, from a Remote Settings `nimbus-desktop-experiments` changeset, what the generator of the Nimbus rollouts reads.

The whole changeset (more than a megabyte, with every recipe Mozilla ever published for the collection, targeting that
names third-party add-ons included) is not kept in the repository. This script reads it from a file outside the repository
and writes captures/nimbus/nimbus-desktop-experiments.extract.<date>.json:

  * `source`: where the changeset was read (url, changeset timestamp, collection last-modified, read date), the sha256 and
    the size of the whole file, and the command that writes the extract again;
  * `selected`: the records the selection of the generator (gen_tables.nimbus_selection, the same call the generator makes)
    keeps, each one whole and unchanged, because the profile stores the whole recipe;
  * `excluded`: for every other record its slug and the reason the same selection gives.

Nothing is decided here: the selection is the generator's. Run it on the changeset and its metadata:

    python scripts/retail/extract_nimbus_record.py --record <changeset>.json --meta <changeset>.meta.json

(the metadata is the `.meta.json` kept beside the changeset when it was read: url, read_date, changeset_timestamp,
collection_last_modified, sha256, size). The same bytes in, the same extract out.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_tables as gen  # noqa: E402

SOURCE_FIELDS = ("url", "bucket", "collection", "changeset_timestamp", "collection_last_modified", "read_date")


def extract_name(read_date: str) -> str:
    """captures-relative name of the extract of a changeset read on `read_date` (YYYY-MM-DD)."""
    return f"nimbus/nimbus-desktop-experiments.extract.{read_date.replace('-', '')}.json"


def build(record_bytes: bytes, meta: Dict[str, Any], record_name: str, meta_name: str, version: str) -> Dict[str, Any]:
    """The extract of a changeset (its bytes and its metadata) for Firefox `version`."""
    sha256 = hashlib.sha256(record_bytes).hexdigest()
    if sha256 != meta["sha256"] or len(record_bytes) != meta["size"]:
        raise SystemExit(f"{record_name}: its bytes are not the sha256 and the size its metadata names")
    records = json.loads(record_bytes)["changes"]
    selected, excluded = gen.nimbus_selection(records, version)
    slugs = [s["slug"] for s in selected] + [e["slug"] for e in excluded]
    if len(slugs) != len(records) or len(set(slugs)) != len(records):
        raise SystemExit("a record is in both lists, in neither, or its slug is used twice")
    return {
        "format": gen.NIMBUS_EXTRACT_FORMAT,
        "source": {
            **{k: meta[k] for k in SOURCE_FIELDS},
            "file": record_name,
            "sha256": sha256,
            "size": len(record_bytes),
            "record_count": len(records),
            "command": f"python scripts/retail/extract_nimbus_record.py --record {record_name} --meta {meta_name}",
        },
        "firefox_version": version,
        "selected": [s["recipe"] for s in selected],
        "excluded": excluded,
    }


def dumps(extract: Dict[str, Any]) -> bytes:
    return (json.dumps(extract, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--record", type=Path, required=True, help="the whole changeset, outside the repository")
    parser.add_argument("--meta", type=Path, required=True, help="its .meta.json")
    parser.add_argument("--out", type=Path, help="default: captures/<extract name> of the read date")
    args = parser.parse_args()
    meta = json.loads(args.meta.read_text(encoding="utf-8"))
    version = json.loads(gen.SEAL_FILE.read_text(encoding="utf-8"))["upstream_version"]
    extract = build(args.record.read_bytes(), meta, args.record.name, args.meta.name, version)
    out = args.out or gen.cf.CAPTURES / extract_name(meta["read_date"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(dumps(extract))
    print(f"wrote {out.name}: {len(extract['selected'])} selected, {len(extract['excluded'])} excluded")


if __name__ == "__main__":
    main()
