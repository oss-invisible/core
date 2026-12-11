# Retail captures

Every value of the core that was measured on retail Firefox (or on Windows) is
written in one place, and that place is generated from a dated capture by a
script. This page is the format of a capture, the registry that lists every
pinned value, and the way a table is regenerated. The gate is
`tests/test_pinned_tables_are_generated.py`.

## What a capture is

One visit of the host-gate page (`captures/pages/host-gate-1.html`, format
`host-gate/1`) to one retail Firefox on one host. The page returns, as JSON,
everything a page can read that depends on Firefox's code and the host and not
on a session: navigator, screen, media capabilities, WebGPU, WebGL, system
colours and fonts, and about three thousand text and canvas measurements.

```
captures/
  pinned.json                                     the registry (below)
  pages/host-gate-1.html                          the page that takes a capture
  firefox-<version>/<host>/<date>-dpr<x>/
    items.json                                    the answers
    meta.json                                     where, with what, and what the raw file was
```

* `<host>` is `github-runner` or `windows-11-desktop`. A GitHub Windows runner has
  no GPU, a display scale of 1 and no user settings, so it captures only what is
  born in Firefox's code. What depends on Windows 11, on a GPU or on another
  display scale is captured on a Windows 11 desktop, by hand: such an entry of the
  registry says which host it needs.
* `<x>` is the display scale the capture asked for (`1`, `1.25`, `1.5`, `1.75`,
  `2`); `meta.json` also holds the scale the page read.

### items.json

The `items` of the host-gate/1 result, with every image payload
(`{w, h, enc, data}`, `data` being base64 of the pixels or of a PNG) replaced by
`{w, h, enc, sha256}` where `sha256` is the digest of the **decoded** bytes. The
raw file is therefore a few megabytes and `items.json` below one: the digests are
enough to compare a later capture, and the raw file stays in the measurement
archive named in `meta.json`.

The bytes are deterministic: one item per line, keys sorted, compact values,
ASCII (`\uXXXX` escapes), one final newline. `scripts/retail/capture_format.py` is
the only writer, and the test re-serialises every file to check it. `.gitattributes`
keeps captures and the generated tables out of line-ending conversion, so the same
bytes are checked on Linux and on a Windows checkout.

### meta.json

| field | meaning |
|---|---|
| `format`, `items_format` | `retail-capture/1`, `host-gate/1` |
| `firefox_version`, `build_id`, `build_id_source` | the retail version; its BuildID when known, and where that came from |
| `installer` | `{url, sha256}` of the installer the retail was installed from, when known (else `null`) |
| `host` | `{kind, os_build, gpu_family}`: the host kind, the OS build when the capture recorded it (else `null`) and the GPU as a family (for example `Intel integrated`), never the exact string |
| `dpr`, `dpr_asked` | the display scale the page read, and the one asked for |
| `date` | day of the capture |
| `page` | `{path, sha256, served_sha256}`: the page in this repository, and the file that was actually served when they differ (see below) |
| `items` | `{count, images, renamed_keys, redacted, sha256}`: `sha256` is the digest of `items.json` |
| `redacted` | every key (path inside an item, joined by a vertical bar) replaced by `<redacted: capture host>` by the rule below |
| `dropped_rows` | for a kept list whose rows are the host's own (`capture_format.ROW_KEEP`), the item and the rule: the rows outside it are removed, not replaced, so their number is not left behind |
| `noise_keys` | the names of the values that vary between two launches of the same build (a random PNG chunk, timings); their values are not kept |
| `raw` | `{sha256, size, kept}`: the digest of the full raw capture and where it is kept; `sha256_before_rewrite` when the archive rewrote item keys in the file after the page returned it |

### What a public capture keeps

A capture is taken from a person's machine and published, so it carries no value of that host that
nothing reads. The importer keeps an item only when (a) a generator reads it
(`gen_tables.READS`), (b) a `by-hand` entry of the registry cites it as its measurement, or (c) it
is a constant of Firefox itself (ICU's `supported_*` lists). Everything else, among it the time
zone, the UTC offsets and local date strings, the voices, the core count, the screen and window
sizes, the installed fonts, the canvas and text measurements and the GPU strings, is replaced by
`<redacted: capture host>`, by the rule `capture_format.KEEP` / `DROP`, and listed in
`meta.json`. A kept list whose rows are partly the host's own keeps the rows a table needs and drops
the others (`capture_format.ROW_KEEP`: of the speechSynthesis voices, the en-US rows), and `meta.json` says
it in `dropped_rows`. A table or an entry that needs another item adds it to `KEEP` in the same commit, with
a re-import. The raw capture, which has everything, stays in the private archive named in
`meta.raw.kept`. `tests/test_pinned_tables_are_generated.py` asserts that no value outside the rule
survives and that every item a reader needs does.

When a name of a studied system is part of a probe name, the importer rewrites it
inside item **keys** (never values) and the page copy carries the same rewrite (its one object key is quoted, so the script stays valid);
`page.served_sha256` is the digest of the page as it was served.

### Importing a capture

```
python scripts/retail/import_host_gate.py RAW.json --firefox-version 159.0 \
    --host windows-11-desktop --date 2026-10-31 --dpr-label 1.25 \
    --raw-kept "<where the full raw file is kept>" [--build-id ...] [--os-build ...]
```

It prints the sha256 of the new `items.json`. A capture is never edited by hand. When the archive already
rewrote item keys in the raw file, `--raw-sha256-before-rewrite` and `--keys-rewritten-in-raw` carry what the
archive's own `meta.json` says about that rewrite into this `meta.json`.

## The registry: captures/pinned.json

One entry per pinned value of the core. `m5` is the row of the inventory of values
pinned to the retail (R01 to R50); a row with two tables has two entries. `status`:

| status | meaning |
|---|---|
| `generated` | `generator` regenerates `output` from `sources` (capture directories with the sha256 of their `items.json`). The committed bytes are what it writes |
| `by-hand` | the value is typed in the code. `measurement` names the capture file that bears on it (with `covers` and `differs`), or says it is missing and what evidence exists; `host_needed` names the host a new capture needs; `capture_plan` says when a GitHub runner could capture it |
| `none-page` | no page can read it. `produced_today` says how: a script, a test, or by hand |
| `pending` | a table not yet classified; none is left |
| `elsewhere` | written in another repository (`repo`) |

A table is `generated` only when regenerating it from the capture gives exactly the
value the core has. Where the capture gives another value, or does not carry a row,
the table is not changed: it stays `by-hand` and the difference is written in
`measurement.differs`.

## Generated tables

`scripts/retail/gen_tables.py` holds one generator per table; each reads captures
and returns the bytes of one file under `src/invisible_core/data/retail/`, which
the module that needs it loads through `invisible_core._retail.table(name)`:

| table | file | read by |
|---|---|---|
| R01 navigator identity | `navigator.json` | `constants.py` (UA template, platform, oscpu, appVersion) |
| R19 encode support | `media_encode.json` | `prefs._WIN_ENCODE_SUPPORT` |
| R22 WebGPU features and limits | `webgpu.json` | `prefs._WIN_WEBGPU_FEATURES`, `prefs._WIN_WEBGPU_LIMITS`, and the WebGPU test |
| R23 WebGL extension lists | `webgl_extensions.json` | `_webgl_personas._gpu_pool` (every Windows persona), and the extensions test |
| R32 system fonts (shell font, form-control font, monospace size) | `system_fonts.json` | `_fpforge/profile.py` (`FONT_UI_*`, `FONT_DIALOG_FAMILY`, `FONT_MONOSPACE_SIZE`) |
| R36 en-US voices | `voices.json` | `_fpforge/profile.py` (`VOICES`, and the en-US rows of `VOICES_IT`) |
| R37 storage quota | `storage_quota.json` | `_fpforge/_sampler.py` (every cell of the storage table) |
| N01 Nimbus rollouts of every Windows release user | `nimbus_rollouts.json` | `_nimbus_profile.py` (the stores of a new profile) |

```
python scripts/retail/gen_tables.py            write every table
python scripts/retail/gen_tables.py --check    fail when a committed table is not what the captures give
```

The N01 table is read from an extract of a pinned Remote Settings record and from files of the Firefox source, not from a
capture of a page: `captures/nimbus/nimbus-desktop-experiments.extract.<date>.json` holds the records the selection keeps
(each whole and unchanged), the slug and the reason of every other record, and where the whole changeset was read (url,
timestamps, read date, its sha256 and size) with the command that writes the extract again; its sha256 is in the registry.
The whole changeset is not in the repository: `scripts/retail/extract_nimbus_record.py --record <changeset> --meta <its
.meta.json>` makes the extract from it with the selection of the generator. The other source is
`captures/firefox-<version>-source/<path>.gz`, the files of the engine's release exactly as at its tag
(`scripts/retail/pin_firefox_source.py`; the tag, the commit, the git blob sha1 and the sha256 beside each, recomputed by a
test). The version is the sealed engine's (`seal.json`).
`scripts/retail/nimbus_rollouts.py` holds the selection (a rollout, `firefox_desktop`, release or no channel field,
100% bucket, not paused, no Labs opt-in, no end date, no locale list, one branch, a targeting that
`scripts/retail/nimbus_targeting.py` decides TRUE for every Windows release user of that version, and every feature in the
feature manifest of that Firefox). Every other record is in `excluded` with its reason, and a targeting the evaluator
cannot decide says which part (`targeting form not known: <part>`): being unsure is exclusion. Two selected rollouts of a
feature that does not allow co-enrollment make the generator refuse. `scripts/retail/nimbus_firefox.py` reads from the pinned
source what each rollout stores as `setPrefs` (the pref, its branch, and the value it had before: on the default branch, the
value of a release build on Windows, which `nimbus_prefs.py` reads from `StaticPrefList.yaml`, `all.js` and `firefox.js`
and refuses to guess), the migration prefs of a returning profile, the schema and pragmas of the shared datastore and the
shape of the two stores. The core writes them into a NEW profile before the first start (`_nimbus_profile.py`), and Firefox
applies the rollouts' prefs itself from them. The generator makes the selection again on the records of the extract's
`selected` and refuses an extract whose records are not all selected. To refresh the record, save the changeset again
outside the repository, run the extract script (it writes the extract of the new read date), pin the extract in the
registry and run the generator.

A generator holds no retail value: it chooses an order and a spelling (it unescapes a CSS identifier, it
turns bytes into megabytes). When two
captures disagree it fails instead of choosing. `scripts/` and `captures/` are not
shipped in the wheel; the generated JSON is.

## Adding or refreshing a value

1. Take the capture on the host the registry names (the page and a Firefox, nothing
   else) and import it. A `github-runner` capture is taken by a workflow:
   [retail-runner-capture.md](retail-runner-capture.md).
2. Change or add the generator, run it, and commit the table with the capture.
3. Put the entry in `pinned.json` with the new `items_sha256`.

A value with no capture file is never made `generated` by typing it into a
generator.
