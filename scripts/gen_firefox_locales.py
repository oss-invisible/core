"""Generates `_firefox_locales.py`: the locales Firefox ships for Windows and the language list it answers for each.

The sources are two files of the Firefox source tree, kept here byte for byte in `scripts/tables/sources/` (their SHA-256 are
pinned and a file that does not match is refused), taken from Firefox 162.0.2 (tag FIREFOX_162_0_2_RELEASE):

* `browser/locales/shipped-locales`: one build per line. `ja-JP-mac` is the macOS build and the product is a Firefox on Windows, so
  it is left out.
* `intl/locale/rust/locale_service_glue/src/lib.rs`, kept as `locale_service_glue.rs`: the arms of
  `locale_service_default_accept_languages`. The code around the arms is compared whole and each arm must have one of the forms of
  `ARMS`: a function the script does not read whole is refused, never read in part.

    python scripts/gen_firefox_locales.py            # regenerates
    python scripts/gen_firefox_locales.py --check    # 1 if stale

Do not hand-edit the output. To follow a new Firefox: replace the files, their SHA-256 and the version above, and run it.
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCES = ROOT / "scripts" / "tables" / "sources"
OUT = ROOT / "src" / "invisible_core" / "_firefox_locales.py"
FIREFOX = "162.0.2"
SHIPPED_PIN = "1b48b7b4e09acebe0fbd59462cc31079ce1f5e058b514b4888f59d70c0cfa7b7"
#: The line of shipped-locales that is not a Windows build.
MACOS_ONLY = "ja-JP-mac"

GLUE = "locale_service_glue.rs"
GLUE_PIN = "967b86a78c5be5500d6b6a9c5fac4f4a53a90d4ebb8041b9bfe9748758bafb25"
FUNCTION = 'pub extern "C" fn locale_service_default_accept_languages('
#: The code around the arms, compared whole with its spaces joined: a change there changes what the arms mean.
HEAD = (FUNCTION + "name: &nsACString, out: &mut nsACString) { let mut add_en_us = true; let lang; let fmt; "
        "let langs = match langid_for_mozilla(name) { Ok(langid) => { lang = langid.language; match lang.as_str() { ")
TAIL = ('_ => { if langid.region.is_some() { let region = langid.region.unwrap(); fmt = format!("{lang}-{region}, {lang}"); '
        'fmt.as_str() } else { lang.as_str() } } } } Err(_) => { add_en_us = false; "en-US, en" } }; '
        'if add_en_us { out.assign(format!("{langs}, en-US, en").as_str()) } else { out.assign(langs) } }')
#: The forms an arm can have.
ARMS = (
    ("plain", r'"([a-z]+)" => "([^"]*)", '),
    ("alone", r'"([a-z]+)" => \{ add_en_us = false; "([^"]*)" \} '),
    ("valencia", r'"ca" if langid\.variants\.get\(0\) == Some\(&variant!\("valencia"\)\) => "([^"]*)", '),
    ("zh_cn", r'"zh" if langid\.region == Some\(region!\("CN"\)\) => "([^"]*)", '),
    ("en", r'"en" => \{ add_en_us = false; match langid\.region \{ Some\(region\) => match region\.as_str\(\) \{ '
           r'((?:"[A-Z]{2}" => "[^"]*", )+)_ => "([^"]*)", \}, _ => "([^"]*)", \} \} '),
)


def pinned(name: str, pin: str) -> str:
    path = SOURCES / name
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin:
        sys.exit(f"{path}: not the pinned {name}")
    return data.decode("utf-8")


def builds(text: str) -> "tuple[str, ...]":
    """The Windows builds of ``shipped-locales``: every line but the one of the macOS build, each line one name."""
    lines = text.splitlines()
    for line in lines:
        if line.split() != [line]:
            sys.exit(f"shipped-locales: a line that is not one name: {line!r}")
    if len(set(lines)) != len(lines) or MACOS_ONLY not in lines:
        sys.exit(f"shipped-locales: a name twice, or no {MACOS_ONLY} line")
    return tuple(line for line in lines if line != MACOS_ONLY)


def accept_languages(text: str) -> "dict[str, object]":
    """The arms of `locale_service_default_accept_languages`, under the names the generated module gives them."""
    if text.count(FUNCTION) != 1:
        sys.exit("lib.rs: not one locale_service_default_accept_languages")
    body = text[text.index(FUNCTION):]
    body = body[:body.index("\n}\n") + 2]
    flat = " ".join(re.sub(r"//[^\n]*", "", body).split())
    if not flat.startswith(HEAD) or not flat.endswith(TAIL):
        sys.exit("lib.rs: the code around the arms changed")
    arms = flat[len(HEAD):-len(TAIL)]
    table, alone, single = {}, {}, {}
    while arms:
        for form, pattern in ARMS:
            found = re.match(pattern, arms)
            if found:
                break
        else:
            sys.exit(f"lib.rs: an arm of a form this script does not know: {arms[:80]!r}")
        arms = arms[found.end():]
        if form in ("plain", "alone"):
            if found[1] in table or found[1] in alone:
                sys.exit(f"lib.rs: two arms for {found[1]!r}")
            (table if form == "plain" else alone)[found[1]] = found[2]
        elif form in single:
            sys.exit(f"lib.rs: two {form} arms")
        else:
            single[form] = found.groups()
    if set(single) != {"valencia", "zh_cn", "en"}:
        sys.exit(f"lib.rs: the arms of valencia, zh-CN and English, found {sorted(single)}")
    regions, inner, outer = single["en"]
    if inner != outer:
        sys.exit("lib.rs: English without a region differs from English of another region")
    return {"ACCEPT_LANG_TABLE": table, "ACCEPT_LANG_NO_EN": alone,
            "ACCEPT_LANG_EN": dict(re.findall(r'"([A-Z]{2})" => "([^"]*)"', regions)), "ACCEPT_LANG_EN_ELSE": outer,
            "ACCEPT_LANG_CA_VALENCIA": single["valencia"][0], "ACCEPT_LANG_ZH_CN": single["zh_cn"][0]}


#: The comment the generated module carries above a name of `accept_languages`.
COMMENTS = {
    "ACCEPT_LANG_TABLE": 'By the language of the app locale: the lists Firefox follows with ", en-US, en".',
    "ACCEPT_LANG_NO_EN": "The lists it answers alone (`add_en_us = false`).",
    "ACCEPT_LANG_EN": "English, by the region of the app locale, and for any other region or none; no tail.",
    "ACCEPT_LANG_CA_VALENCIA": "The `ca-valencia` and `zh-CN` arms, both followed by the tail.",
}


def _wrapped(items: "list[str]", width: int = 118) -> "list[str]":
    lines, line = [], "   "
    for item in items:
        if len(line) + len(item) + 2 > width:
            lines.append(line)
            line = "   "
        line += f" {item},"
    return lines + [line]


def render() -> str:
    shipped = builds(pinned("shipped-locales", SHIPPED_PIN))
    lists = accept_languages(pinned(GLUE, GLUE_PIN))
    lines = [f'"""GENERATED by scripts/gen_firefox_locales.py from Firefox {FIREFOX}. Do not edit.', "",
             f"shipped-locales sha256 {SHIPPED_PIN}", f"{GLUE} sha256 {GLUE_PIN}", '"""', "",
             f"#: The locales Firefox ships for Windows: shipped-locales without the macOS build {MACOS_ONLY}.",
             "FIREFOX_BUILDS = frozenset((", *_wrapped([repr(name) for name in shipped]), "))"]
    for name, value in lists.items():
        lines.append("")
        if name in COMMENTS:
            lines.append(f"#: {COMMENTS[name]}")
        if isinstance(value, dict):
            lines += [f"{name} = {{", *_wrapped([f"{key!r}: {answer!r}" for key, answer in value.items()]), "}"]
        else:
            lines.append(f"{name} = {value!r}")
    return "\n".join(lines) + "\n"


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the generated module is stale")
    text = render()
    if parser.parse_args(argv).check:
        stale = not OUT.is_file() or OUT.read_text(encoding="utf-8") != text
        if stale:
            print(f"{OUT}: stale, run python scripts/gen_firefox_locales.py")
        return 1 if stale else 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
