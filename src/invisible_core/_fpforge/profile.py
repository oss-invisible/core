"""The profile a seed describes: every field declared once, on its dataclass, with how it is made (#419)."""
from __future__ import annotations

import zipfile
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Dict, List, Tuple, cast

from ..data import RETAIL, read
from .._webgl_personas import _gfx_devices
from .. import constants
from ..constants import MSAA_SAMPLES, TASKBAR_PX, WINDOW_FRAME_BY_DPR, WindowFrame, declared_maximized_ui  # noqa: F401
from ..window_frame import WINDOWS_SCALES, check_panel, css_of_device, max_offered_scale, offers_scale
from .draw import draw
from .pick import Option, options_of, pick_option
from .declare import Content, between, constant, derived, drawn, matching, one_of, part, the_seed
from .palette import PALETTE

#: The rasterisation parameters a Windows machine reports, and the FreeType
#: equivalents that make the Linux build produce the same coverage curve.
#: DirectWrite reads them from the machine's own ClearType settings, which
#: differ per monitor and per user; a value that varies with the HOST is the
#: thing being closed here. Every persona is the untuned machine until the shares
#: of the users' tunings are measured (#419).
#:
#: 1800 and 100 are the key of the untuned machine, measured on retail Firefox
#: 151 with its ClearType untuned: its coverage ladder is the 1800/100 one
#: ([B361]). 2200 is DirectWrite's API default, not a machine's.
FONT_CLEARTYPE_GAMMA = 1800
FONT_CLEARTYPE_CONTRAST = 100
FONT_CLEARTYPE_LEVEL = 100
FONT_CLEARTYPE_PIXEL_STRUCTURE = 1
#: ⛔ 0 = DWRITE_RENDERING_MODE_DEFAULT, and that is NOT "let the machine
#: decide": DEFAULT tells DirectWrite to pick the mode from the text SIZE and
#: from the font's `gasp` table. The size is the page's, the font is OURS, so the
#: choice is computed from things we declare and no value enters from the host.
#: The other five modes are constants that suppress that choice.
#:
#: Until 2026-08-17 this was 5 (NATURAL_SYMMETRIC), which snaps to the pixel grid
#: at no size at all. Measured against a signed retail 151.0 over ten drawings,
#: with the privileged screenshot rather than a canvas read - distinct grey
#: levels per drawing:
#:
#:   retail    varies 9-17 with the SIZE (9-12 below 24px, 17 above)
#:   mode 5    16-19 at any size, 0 matches out of 10
#:   mode 0    6 matches out of 10, and gets every small size right
#:
#: And on the SET of values, which counts for more than the tally: retail uses 20
#: distinct greys, mode 0 shares 17 of them with only 2 strangers, mode 5 shares
#: 16 with 6 strangers. The full sweep of all six modes is in
#: `70-known-bugs.md` [B152]: 5 is the WORST of the six.
FONT_CLEARTYPE_RENDERING_MODE = 0
FONT_FREETYPE_GAMMA = 220
FONT_FREETYPE_CONTRAST = 100

#: 24 is what every ordinary Windows desktop reports. Declared rather than read
#: from the panel: a wide-gamut monitor answers 30, and a persona claiming an
#: office laptop with a 30-bit display is a contradiction a page can read.
SCREEN_COLOR_DEPTH = 24

#: An ordinary office monitor, see ScreenProfile.refresh_hz.
SCREEN_REFRESH_HZ = 60

#: The five Windows English (United States) voices, in the order the binary
#: parses them (`name|lang|default|local`). See HardwareProfile.voices for why
#: this is not per-locale yet.
#:
#: ⛔ NONE IS THE DEFAULT, AND MARK COMES BEFORE ZIRA, as retail Windows
#: Firefox 151 lists them (measured 2026-10-13: David, Mark, Zira, then the
#: Desktop voices, every one `default` false and `localService` true). Gecko's
#: SAPI backend only ever calls AddVoice and never SetDefaultVoice
#: (dom/media/webspeech/synth/windows/SapiService.cpp), so on Windows no voice
#: is the default. Until 43.39.0 David was the default and Zira came second,
#: and a page reads both from `speechSynthesis.getVoices()`.
#:
#: The rows are generated from the retail captures (`data/retail/voices.json`,
#: R36 of captures/pinned.json) and written nowhere else.
_EN_VOICES = read("voices", RETAIL)["voices"]
VOICES = ",".join(_EN_VOICES)

#: The voices of an English (United States) Windows with the Italian language
#: added, in the order retail Firefox 151 lists them - measured 2026-10-15 on
#: such a machine (UI en-US, speech tokens for en-US and it-IT in
#: HKLM/SOFTWARE/Microsoft/Speech and Speech_OneCore): the five en-US voices and
#: Cosimo, Elsa and Elsa Desktop, interleaved as SAPI enumerates them, none the
#: default. A REAL configuration and nothing more: an Italian-UI Windows has not
#: been measured and may list different voices (70-known-bugs.md [B315]).
#: The five en-US rows are the generated table's (`_EN_VOICES`); the three Italian
#: rows are typed here, a measurement the registry keeps as R36.it (by hand).
VOICES_IT = ",".join([
    _EN_VOICES[0],
    _EN_VOICES[1],
    _EN_VOICES[2],
    "Microsoft Cosimo - Italian (Italy)|it-IT|0|1",
    "Microsoft Elsa - Italian (Italy)|it-IT|0|1",
    _EN_VOICES[3],
    _EN_VOICES[4],
    "Microsoft Elsa Desktop - Italian (Italy)|it-IT|0|1",
])

#: The voices a session declares, by the primary language of its first
#: language tag. Only what has been measured on a real Windows is here; a
#: language with no row gets VOICES, the en-US set every session declared until
#: 2026-10-16, because inventing another language's voice names is the guess
#: this table exists to avoid. Each new row is a measurement, never a guess.
VOICES_BY_LANGUAGE = {
    "en": VOICES,
    "it": VOICES_IT,
}


def voices_for(language_tag: str) -> str:
    """The declared voices for a session whose first language is `language_tag`."""
    return VOICES_BY_LANGUAGE.get(language_tag.split("-")[0].lower(), VOICES)

#: One fake audio input and one fake video input, on every host.
FAKE_MEDIA_DEVICES = True

#: Cookies, localStorage, sessionStorage and indexedDB all working, which is
#: what a real desktop Firefox reports.
STORAGE_ENABLED = True

#: An ordinary desktop with no accessibility setting turned on: Windows' animation effects and transparency effects on, no inverted colours,
#: no high-contrast theme. Four independent facts (`HardwareProfile`), each a boolean the media feature it names reads.
REDUCED_MOTION = False
REDUCED_TRANSPARENCY = False
INVERTED_COLORS = False
ACCESSIBILITY_THEME = False

#: The files a page can ask the branding for, under chrome://branding/content/
#: and resource://usercontext-content/branding/ - every name the branding
#: package of the Firefox the engine is built from answers (its jar.mn; the
#: archives are written by scripts/gen_branding_archives.py from the Mozilla
#: tag in branding/SOURCE.json). A page reads them (the about dialog's
#: stylesheet rules, the wordmarks' boxes, the images' sizes) and they tell a
#: build from the retail one, so by engine rule 7 they live here and nowhere
#: else: the engine keeps no stealth copy and serves the declared archive
#: (`zoom.stealth.branding.archive`, netwerk/protocol/res/StealthBranding.h).
BRANDING_FILES = (
    "about.png", "about-logo.png", "about-logo.svg", "about-logo@2x.png",
    "about-wordmark.svg", "about-logo-private.png", "about-logo-private@2x.png",
    "document.ico", "document_pdf.svg", "firefox-wordmark.svg",
    "icon16.png", "icon32.png", "icon48.png", "icon64.png", "icon128.png",
    "aboutDialog.css",
)

#: The sets this package ships, as invisible_core/branding/<set>/branding.zip:
#: "official" is the retail brand byte for byte, "unofficial" the one an
#: unbranded build ships. An ARCHIVE, not a directory: the engine serves it as
#: jar:, the channel class the retail serves its own branding with out of
#: omni.ja, and a file: channel is told apart by a page (it keeps the type a
#: loader suggests, so a PNG loaded as a script or a stylesheet LOADS). Each
#: set's licence sits beside the archive, not in it, because whatever is in the
#: archive a page can load.
BRANDING_SETS = ("official", "unofficial")

#: The retail brand, which is what a page expects of a Firefox.
BRANDING = "official"

#: The canonical Windows values. Not sampled - see FontProfile for why.
#: Generated from the retail captures (`data/retail/system_fonts.json`, R32 of
#: captures/pinned.json); the size is a string because Preferences::GetFloat parses text,
#: the monospace size an int (Firefox ships 13 on Windows, 12 in its Unix block).
_SYSTEM_FONTS = read("system_fonts", RETAIL)
FONT_UI_FAMILY = _SYSTEM_FONTS["ui_family"]
FONT_UI_SIZE = _SYSTEM_FONTS["ui_size"]
#: Windows' form-control font name, see FontProfile.dialog_family.
FONT_DIALOG_FAMILY = _SYSTEM_FONTS["dialog_family"]
FONT_MONOSPACE_SIZE = _SYSTEM_FONTS["monospace_size"]

#: The text quality an untuned Windows desktop reports: ClearType.
FONT_SYSTEM_TEXT_QUALITY = 5
#: The values the engine accepts for it; anything else is refused at its read.
SYSTEM_TEXT_QUALITIES = (0, 4, 5)

#: DirectWrite's grayscale coverage ladder, 17 levels, per (gamma, contrast).
#: Lives here rather than in the binary's font manifest because it is not a
#: property of any font file: it is what the Windows rasteriser does to a glyph
#: edge. MEASURED, not computed: no formula reproduces these bytes (the closest
#: model misses by 1 on a quarter of the values), so the file is generated from
#: captures of retail Firefox and never edited by hand ([B361]).
COVERAGE_LADDERS = {
    (int(row["gamma"]), int(row["contrast"])): tuple(int(v) for v in row["ladder"])
    for row in read("coverage_ladders")["ladders"]
}


def coverage_ladder(gamma: int, contrast: int) -> Tuple[int, ...]:
    """The ladder (gamma, contrast) draws, refused when it was never measured.

    The domain is finite and known: a key without a measured row has no ladder
    to send, and inventing one would be the second source this replaced.
    """
    key = (int(gamma), int(contrast))
    if key not in COVERAGE_LADDERS:
        raise ValueError(
            "no measured coverage ladder for ClearType gamma %d, contrast %d; "
            "the measured keys are %s" % (key[0], key[1], sorted(COVERAGE_LADDERS)))
    return COVERAGE_LADDERS[key]


def branding_archive(branding: str) -> Path:
    """The zip archive holding the files of a declared branding."""
    if branding in BRANDING_SETS:
        return (Path(__file__).resolve().parent.parent / "branding" / branding
                / "branding.zip")
    return Path(branding)


def check_branding_archive(archive: Path) -> None:
    """Refuse a branding archive that is not exactly BRANDING_FILES at its root.

    A missing file is a load a page sees fail where the retail answers; an extra
    one, or one under a directory, is a file a page can load where the retail
    has none. Either is a difference from the browser the session claims to be,
    so neither is accepted; the engine refuses the same archives.
    """
    if not archive.is_file():
        raise ValueError(f"branding archive {str(archive)!r} does not exist")
    try:
        with zipfile.ZipFile(archive) as z:
            names = z.namelist()
    except zipfile.BadZipFile as exc:
        raise ValueError(f"branding archive {str(archive)!r} is not a zip: {exc}") from exc
    nested = sorted(n for n in names if "/" in n)
    duplicated = sorted({n for n in names if names.count(n) > 1})
    missing = sorted(set(BRANDING_FILES) - set(names))
    extra = sorted(set(names) - set(BRANDING_FILES) - set(nested))
    if nested or duplicated or missing or extra:
        raise ValueError(
            f"branding archive {str(archive)!r} must hold exactly the "
            f"{len(BRANDING_FILES)} branding files at its root: missing {missing}, "
            f"extra {extra}, not at the root {nested}, duplicated {duplicated}")


def _branding(value: object) -> str:
    """The declared branding, refused at birth if it does not describe one.

    The engine would refuse too, but only once a page asked for the branding,
    as a failed load; here it is the caller who passed the value that hears
    about it, at the moment it is passed.
    """
    if isinstance(value, str) and value in BRANDING_SETS:
        return value
    if not isinstance(value, (str, Path)) or not Path(value).is_absolute():
        raise ValueError(
            f"branding {value!r} is neither a set this package ships "
            f"({list(BRANDING_SETS)}) nor the absolute path of a zip archive")
    archive = Path(value).resolve()
    check_branding_archive(archive)
    return str(archive)


#: navigator.storage.estimate().quota in MB: Firefox caps a group at 10 GiB (QuotaManager::GetGroupLimitForLimit), so
#: every machine with a disk of 100 GiB or more reports it.
STORAGE_QUOTA_MB = read("storage_quota", RETAIL)["quota_mb"]

# ──────────────────────────────────────────────────────────────────────
#  The font manifest, verbatim.
#
#  GENERATED - produced by scripts/gen_bundle_font_manifest.py in the Firefox
#  tree from the 143 bundled font files, and pasted here. Do not hand-edit: the
#  numbers are read out of each face's OS/2, hhea and head tables (the weight of a static face is DirectWrite's), so a value
#  typed here would describe a font that does not exist.
#
#  A raw string on purpose: the alias comment carries two backslashes
#  (HKLM\...\FontSubstitutes) and a cooked literal would turn them into escape
#  sequences, which is the same corruption this project has hit four times
#  through shell heredocs.
#
#  It lives beside the other font values rather than in a data file so the
#  profile is the single object that says what Windows looks like.
# ──────────────────────────────────────────────────────────────────────

FONT_MANIFEST = r"""# bundle-fonts.list v3 - generated by scripts/gen_bundle_font_manifest.py; do not edit by hand
# NOTE: the L| coverage ladder was removed 2026-08-08. It is not a property
#   of any font FILE - it is what the rasteriser does to a glyph edge - so it
#   is declared by invisible_core and delivered as a pref. Keeping it here as
#   well would have been a second copy of a value with one owner.
# A|alias|target  - Windows font substitutes, applied on EVERY OS in place of
#   the per-host lookup of HKLM\...\FontSubstitutes. Sources: that table of the
#   reference Windows (windows-font-source.json), Mozilla's sDirectWriteSubs
#   and the localized names of the bundled fonts (name table, UTF-8).
# f|file|index|w_min|w_max|stretch_min|stretch_max|style|psname|upem|ascent|descent|lineGap|xHeight|capHeight|underlineOffset|underlineSize|strikeoutOffset|strikeoutSize
# v2 adds the vertical metrics, in FONT UNITS (scale by size/upem).
# They exist so no platform backend (DWrite/FreeType/CoreText) computes
# them: each derived its own from the same file and they disagreed on 58
# of 72 families. Descent is positive. See _vertical_metrics().
# P|font|...        - common-fallback prefix used when the character asks for
#   COLOUR presentation; the same list is appended LAST when it asks for
#   monochrome, which is what gfxWindowsPlatform does.
# S|<Script>|font|...- per-script common-fallback list, keyed by the NUMERIC
#   value of mozilla::intl::Script (HAN=17, LATIN=25, ...), read from
#   UnicodeScriptCodes.h so the key cannot drift from the enum.
# T|font|...        - appended after the per-script list, always.
# Y|font|...        - appended only for symbols/punctuation (the character
#   test stays in shared C++: it is Unicode, not a host font engine).
# Z|font|...        - appended after Y.
#   All five come from gfxWindowsPlatform::GetCommonFallbackFonts, PARSED
#   from the tree. They exist because that function is per-platform and the
#   GTK one was a flat list with four Windows names in front - which is why
#   U+4E00 resolves to MS Gothic without it and SimSun with it.
P|Segoe UI Emoji|Twemoji Mozilla
T|Arial
Y|Segoe UI|Segoe UI Symbol|Cambria Math
Z|Arial Unicode MS
S|4|Vrinda|Nirmala UI
S|5|SimSun|SimSun-ExtB
S|6|Gadugi
S|7|Noto Sans Coptic
S|9|Segoe UI Symbol
S|10|Kokila|Nirmala UI
S|11|Nyala|Ebrima
S|12|Segoe UI
S|13|Segoe UI Historic
S|15|Shruti|Nirmala UI
S|16|Raavi|Nirmala UI
S|17|SimSun|SimSun-ExtB
S|18|Malgun Gothic
S|20|Yu Gothic|MS PGothic
S|21|Tunga|Nirmala UI
S|22|Yu Gothic|MS PGothic
S|23|Khmer UI
S|24|Lao UI
S|26|Kartika|Nirmala UI
S|27|Mongolian Baiti
S|28|Myanmar Text
S|29|Segoe UI Historic
S|30|Segoe UI Historic
S|31|Kalinga|Nirmala UI
S|32|Segoe UI Historic
S|33|Iskoola Pota|Nirmala UI
S|34|Estrangelo Edessa
S|35|Latha|Nirmala UI
S|36|Gautami|Nirmala UI
S|37|MV Boli
S|38|Tahoma|Leelawadee UI
S|39|Microsoft Himalaya
S|40|Euphemia
S|41|Microsoft Yi Baiti
S|42|Noto Sans Tagalog
S|43|Noto Sans Hanunoo
S|44|Noto Sans Buhid
S|45|Noto Sans Tagbanwa
S|46|Segoe UI Symbol
S|47|Segoe UI Historic
S|48|Noto Sans Limbu
S|49|Noto Sans Linear B
S|50|Ebrima
S|51|Segoe UI Historic
S|52|Microsoft Tai Le
S|53|Segoe UI Historic
S|54|Yu Gothic|MS PGothic
S|55|Leelawadee UI
S|56|Segoe UI Historic
S|57|Segoe UI Historic
S|58|Noto Sans Syloti Nagri
S|59|Microsoft New Tai Lue
S|60|Ebrima
S|61|Segoe UI Historic
S|62|Noto Sans Balinese
S|63|Noto Sans Batak
S|65|Segoe UI Historic
S|66|Noto Sans Cham
S|71|Segoe UI Historic
S|72|Segoe UI
S|73|SimSun|SimSun-ExtB
S|74|MingLiU|MingLiU-ExtB
S|75|Noto Sans Pahawh Hmong
S|76|Noto Sans Old Hungarian
S|78|Javanese Text
S|79|Noto Sans Kayah Li
S|82|Noto Sans Lepcha
S|83|Noto Sans Linear A
S|84|Noto Sans Mandaic
S|86|Noto Sans Meroitic
S|87|Ebrima
S|88|Segoe UI Historic
S|89|Noto Sans Old Permic
S|90|Microsoft PhagsPa
S|91|Segoe UI Historic
S|92|Noto Sans Miao
S|95|Estrangelo Edessa
S|99|Ebrima
S|101|Segoe UI Historic
S|104|Segoe UI Historic
S|105|Yu Gothic|MS PGothic
S|106|Noto Sans Tai Tham
S|107|Segoe UI Historic
S|108|Segoe UI Historic
S|109|Nirmala UI
S|110|Noto Sans Rejang
S|111|Noto Sans Saurashtra
S|113|Noto Sans Sundanese
S|115|Nirmala UI
S|116|Segoe UI Historic
S|117|Noto Sans Avestan
S|118|Nirmala UI
S|119|Malgun Gothic
S|120|Noto Sans Kaithi
S|121|Noto Sans Manichaean
S|122|Segoe UI Historic
S|123|Noto Sans Psalter Pahlavi
S|125|Segoe UI Historic
S|126|Noto Sans Samaritan
S|127|Noto Sans Tai Viet
S|130|Noto Sans Bamum
S|131|Segoe UI
S|133|Segoe UI Historic
S|134|Noto Sans Bassa Vah
S|135|Noto Sans Duployan
S|136|Noto Sans Elbasan
S|137|Noto Sans Grantha
S|140|Noto Sans Mende Kikakui
S|141|Segoe UI Historic
S|142|Noto Sans Old North Arabian
S|143|Noto Sans Nabataean
S|144|Noto Sans Palmyrene
S|145|Noto Sans Khudawadi
S|146|Noto Sans Warang Citi
S|149|Noto Sans Mro
S|151|Noto Sans Sharada
S|152|Nirmala UI
S|153|Noto Sans Takri
S|157|Noto Sans Khojki
S|158|Noto Sans Tirhuta
S|159|Noto Sans Caucasian Albanian
S|160|Noto Sans Mahajani
S|161|Noto Serif Ahom
S|162|Noto Sans Hatran
S|163|Noto Sans Modi
S|164|Noto Sans Multani
S|165|Noto Sans Pau Cin Hau
S|166|Noto Sans Siddham
S|167|Ebrima
S|168|Noto Sans Bhaiksuki
S|169|Noto Sans Marchen
S|170|Noto Sans Newa
S|171|Gadugi
S|172|SimSun|SimSun-ExtB
S|173|Malgun Gothic
S|182|Noto Sans Hanifi Rohingya
S|188|Noto Sans Wancho
S|200|Urdu Typesetting
S|212|MingLiU|MingLiU-ExtB
A|Arabic Transparent|Arial
A|Arabic Transparent Bold|Arial Bold
A|Arial Baltic|Arial
A|Arial CE|Arial
A|Arial CYR|Arial
A|Arial Greek|Arial
A|Arial TUR|Arial
A|Courier|Courier New
A|Courier New Baltic|Courier New
A|Courier New CE|Courier New
A|Courier New CYR|Courier New
A|Courier New Greek|Courier New
A|Courier New TUR|Courier New
A|Helv|Microsoft Sans Serif
A|Helvetica|Arial
A|MS Sans Serif|Microsoft Sans Serif
A|MS Serif|Times New Roman
A|MS Shell Dlg|Microsoft Sans Serif
A|MS Shell Dlg 2|Tahoma
A|Roman|Times New Roman
A|Script|Mistral
A|Small Fonts|Arial
A|Tahoma Armenian|Tahoma
A|Times|Times New Roman
A|Times New Roman Baltic|Times New Roman
A|Times New Roman CE|Times New Roman
A|Times New Roman CYR|Times New Roman
A|Times New Roman Greek|Times New Roman
A|Times New Roman TUR|Times New Roman
A|Tms Rmn|Times New Roman
A|宋体|SimSun
A|微軟正黑體|Microsoft JhengHei
A|微軟正黑體 Light|Microsoft JhengHei Light
A|微软雅黑|Microsoft YaHei
A|微软雅黑 Light|Microsoft YaHei Light
A|新宋体|NSimSun
A|新細明體-ExtB|PMingLiU-ExtB
A|游ゴシック|Yu Gothic
A|游ゴシック Light|Yu Gothic Light
A|游ゴシック Medium|Yu Gothic Medium
A|細明體-ExtB|MingLiU-ExtB
A|細明體_HKSCS-ExtB|MingLiU_HKSCS-ExtB
A|細明體_MSCS-ExtB|MingLiU_MSCS-ExtB
A|맑은 고딕|Malgun Gothic
A|맑은 고딕 Semilight|Malgun Gothic Semilight
A|ＭＳ ゴシック|MS Gothic
A|ＭＳ Ｐゴシック|MS PGothic
F|Arial
f|arial.ttf|0|400|400|100|100|normal|ArialMT|2048|1854|434|67|1062|1467|-217|150|530|102
f|arialbd.ttf|0|700|700|100|100|normal|Arial-BoldMT|2048|1854|434|67|1062|1466|-217|215|530|102
f|arialbi.ttf|0|700|700|100|100|italic|Arial-BoldItalicMT|2048|1854|434|67|1062|1465|-217|215|530|102
f|ariali.ttf|0|400|400|100|100|italic|Arial-ItalicMT|2048|1854|434|67|1062|1466|-217|150|530|102
f|ariblk.ttf|0|900|900|100|100|normal|Arial-Black|2048|2254|634|0|1062|1466|-256|123|530|102
F|Arial Black
f|ariblk.ttf|0|900|900|100|100|normal|Arial-Black|2048|2254|634|0|1062|1466|-256|123|530|102
F|Bahnschrift
f|bahnschrift.ttf|0|300|300|100|100|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|350|350|100|100|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|400|400|100|100|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|600|600|100|100|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|700|700|100|100|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|300|300|87.5|87.5|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|350|350|87.5|87.5|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|400|400|87.5|87.5|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|600|600|87.5|87.5|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|700|700|87.5|87.5|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|300|300|75|75|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|350|350|75|75|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|400|400|75|75|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|600|600|75|75|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
f|bahnschrift.ttf|0|700|700|75|75|normal|Bahnschrift|2048|1626|422|410|1038|1454|-100|50|622|102
F|Calibri
f|calibri.ttf|0|400|400|100|100|normal|Calibri|2048|1950|550|0|951|1294|-232|134|512|134
f|calibrib.ttf|0|700|700|100|100|normal|Calibri-Bold|2048|1950|550|0|960|1294|-232|134|512|186
f|calibrii.ttf|0|400|400|100|100|italic|Calibri-Italic|2048|1950|550|0|957|1297|-232|134|512|134
f|calibril.ttf|0|300|300|100|100|normal|Calibri-Light|2048|1950|550|0|946|1294|-261|104|512|134
f|calibrili.ttf|0|300|300|100|100|italic|Calibri-LightItalic|2048|1950|550|0|951|1294|-261|104|512|134
f|calibriz.ttf|0|700|700|100|100|italic|Calibri-BoldItalic|2048|1950|550|0|960|1294|-232|134|512|186
F|Calibri Light
f|calibril.ttf|0|300|300|100|100|normal|Calibri-Light|2048|1950|550|0|946|1294|-261|104|512|134
f|calibrili.ttf|0|300|300|100|100|italic|Calibri-LightItalic|2048|1950|550|0|951|1294|-261|104|512|134
F|Cambria
f|cambria.ttc|0|400|400|100|100|normal|Cambria|2048|1946|455|0|956|1365|-125|116|510|102
f|cambriab.ttf|0|700|700|100|100|normal|Cambria-Bold|2048|1946|455|0|992|1365|-105|156|510|102
f|cambriai.ttf|0|400|400|100|100|italic|Cambria-Italic|2048|1946|455|0|956|1365|-125|116|510|102
f|cambriaz.ttf|0|700|700|100|100|italic|Cambria-BoldItalic|2048|1946|455|0|992|1365|-105|156|510|102
F|Cambria Math
f|cambria.ttc|1|400|400|100|100|normal|CambriaMath|2048|1593|455|353|956|1365|-125|116|510|102
F|Candara
f|Candara.ttf|0|400|400|100|100|normal|Candara|2048|1950|550|0|950|1308|-133|20|530|102
f|Candarab.ttf|0|700|700|100|100|normal|Candara-Bold|2048|1950|550|0|950|1308|-133|20|530|102
f|Candarai.ttf|0|400|400|100|100|italic|Candara-Italic|2048|1950|550|0|961|1308|-133|20|530|102
f|Candaral.ttf|0|300|300|100|100|normal|Candara-Light|2048|1950|550|0|950|1303|-75|50|450|50
f|Candarali.ttf|0|300|300|100|100|italic|Candara-LightItalic|2048|1950|550|0|961|1303|-75|50|455|50
f|Candaraz.ttf|0|700|700|100|100|italic|Candara-BoldItalic|2048|1950|550|0|961|1308|-133|20|530|102
F|Candara Light
f|Candaral.ttf|0|300|300|100|100|normal|Candara-Light|2048|1950|550|0|950|1303|-75|50|450|50
f|Candarali.ttf|0|300|300|100|100|italic|Candara-LightItalic|2048|1950|550|0|961|1303|-75|50|455|50
F|Comic Sans MS
f|comic.ttf|0|400|400|100|100|normal|ComicSansMS|2048|2257|597|0|1105|1554|-272|175|630|175
f|comicbd.ttf|0|700|700|100|100|normal|ComicSansMS-Bold|2048|2257|597|0|1105|1554|-272|175|630|175
f|comici.ttf|0|400|400|100|100|italic|ComicSansMS-Italic|2048|2257|597|0|1105|1554|-272|175|630|175
f|comicz.ttf|0|700|700|100|100|italic|ComicSansMS-BoldItalic|2048|2257|597|0|1105|1554|-272|175|630|175
F|Consolas
f|consola.ttf|0|400|400|100|100|normal|Consolas|2048|1884|514|0|1004|1307|-266|144|512|102
f|consolab.ttf|0|700|700|100|100|normal|Consolas-Bold|2048|1884|514|0|1016|1307|-217|194|512|194
f|consolai.ttf|0|400|400|100|100|italic|Consolas-Italic|2048|1884|514|0|1004|1307|-266|144|512|102
f|consolaz.ttf|0|700|700|100|100|italic|Consolas-BoldItalic|2048|1884|514|0|1016|1307|-217|194|512|194
F|Constantia
f|constan.ttf|0|400|400|100|100|normal|Constantia|2048|1950|550|0|928|1406|-154|102|450|100
f|constanb.ttf|0|700|700|100|100|normal|Constantia-Bold|2048|1950|550|0|934|1406|-154|102|450|100
f|constani.ttf|0|400|400|100|100|italic|Constantia-Italic|2048|1950|550|0|938|1406|-154|102|450|100
f|constanz.ttf|0|700|700|100|100|italic|Constantia-BoldItalic|2048|1950|550|0|951|1406|-154|102|450|100
F|Corbel
f|corbel.ttf|0|400|400|100|100|normal|Corbel|2048|1950|550|0|950|1338|-190|120|512|102
f|corbelb.ttf|0|700|700|100|100|normal|Corbel-Bold|2048|1950|550|0|969|1338|-190|120|512|102
f|corbeli.ttf|0|400|400|100|100|italic|Corbel-Italic|2048|1950|550|0|950|1338|-190|120|512|102
f|corbell.ttf|0|300|300|100|100|normal|CorbelLight|2048|1950|550|0|934|1338|-75|50|512|102
f|corbelli.ttf|0|300|300|100|100|italic|CorbelLight-Italic|2048|1950|550|0|934|1338|-75|50|512|102
f|corbelz.ttf|0|700|700|100|100|italic|Corbel-BoldItalic|2048|1950|550|0|969|1338|-190|120|512|102
F|Corbel Light
f|corbell.ttf|0|300|300|100|100|normal|CorbelLight|2048|1950|550|0|934|1338|-75|50|512|102
f|corbelli.ttf|0|300|300|100|100|italic|CorbelLight-Italic|2048|1950|550|0|934|1338|-75|50|512|102
F|Courier New
f|cour.ttf|0|400|400|100|100|normal|CourierNewPSMT|2048|1705|615|0|866|1170|-477|84|530|102
f|courbd.ttf|0|700|700|100|100|normal|CourierNewPS-BoldMT|2048|1705|615|0|908|1212|-477|205|530|102
f|courbi.ttf|0|700|700|100|100|italic|CourierNewPS-BoldItalicMT|2048|1705|615|0|908|1212|-477|205|530|102
f|couri.ttf|0|400|400|100|100|italic|CourierNewPS-ItalicMT|2048|1705|615|0|866|1170|-477|84|530|102
F|Ebrima
f|ebrima.ttf|0|400|400|100|100|normal|Ebrima|2048|2210|514|57|1024|1434|-178|119|530|102
f|ebrimabd.ttf|0|700|700|100|100|normal|Ebrima-Bold|2048|2056|498|59|1024|1434|-178|119|512|102
F|Franklin Gothic
f|framd.ttf|0|400|400|100|100|normal|FranklinGothic-Medium|2048|1877|445|0|0|0|-154|102|530|102
f|framdit.ttf|0|400|400|100|100|italic|FranklinGothic-MediumItalic|2048|1877|445|0|0|0|-154|102|530|102
F|Franklin Gothic Medium
f|framd.ttf|0|400|400|100|100|normal|FranklinGothic-Medium|2048|1877|445|0|0|0|-154|102|530|102
f|framdit.ttf|0|400|400|100|100|italic|FranklinGothic-MediumItalic|2048|1877|445|0|0|0|-154|102|530|102
F|Gabriola
f|Gabriola.ttf|0|400|400|100|100|normal|Gabriola|4096|2800|1296|2867|1405|2286|-280|140|750|140
F|Gadugi
f|gadugi.ttf|0|400|400|100|100|normal|Gadugi|2048|2210|514|0|1024|1434|-178|119|530|102
f|gadugib.ttf|0|700|700|100|100|normal|Gadugi-Bold|2048|2210|514|0|1024|1434|-178|119|530|102
F|Georgia
f|georgia.ttf|0|400|400|100|100|normal|Georgia|2048|1878|449|0|986|1419|-181|101|594|101
f|georgiab.ttf|0|700|700|100|100|normal|Georgia-Bold|2048|1878|449|0|992|1419|-180|122|618|122
f|georgiai.ttf|0|400|400|100|100|italic|Georgia-Italic|2048|1878|449|0|1001|1419|-183|96|589|96
f|georgiaz.ttf|0|700|700|100|100|italic|Georgia-BoldItalic|2048|1878|449|0|1015|1419|-181|120|618|120
F|Impact
f|impact.ttf|0|400|400|75|75|normal|Impact|2048|2066|432|0|1327|1619|-205|102|690|102
F|Ink Free
f|Inkfree.ttf|0|400|400|100|100|normal|InkFree|1000|910|328|0|527|817|-75|50|325|50
F|Javanese Text
f|javatext.ttf|0|400|400|100|100|normal|JavaneseText|2048|2560|2090|0|852|1453|-154|102|512|80
F|Leelawadee UI
f|LeelaUIb.ttf|0|700|700|100|100|normal|LeelawadeeUI-Bold|2048|2210|514|0|1024|1434|-178|119|452|119
f|LeelawUI.ttf|0|400|400|100|100|normal|LeelawadeeUI|2048|2210|514|0|1024|1434|-178|119|452|119
f|LeelUIsl.ttf|0|350|350|100|100|normal|LeelawadeeUI-Semilight|2048|2210|514|0|1024|1434|-178|119|452|119
F|Leelawadee UI Semilight
f|LeelUIsl.ttf|0|350|350|100|100|normal|LeelawadeeUI-Semilight|2048|2210|514|0|1024|1434|-178|119|452|119
F|Lucida Console
f|lucon.ttf|0|400|400|87.5|87.5|normal|LucidaConsole|2048|1616|432|0|0|0|-205|102|579|102
F|Lucida Sans Unicode
f|l_10646.ttf|0|400|400|100|100|normal|LucidaSansUnicode|2048|2246|901|0|0|0|-205|102|579|102
F|MS Gothic
f|msgothic.ttc|0|400|400|100|100|normal|MS-Gothic|256|220|36|0|115|174|-17|19|66|13
F|MS PGothic
f|msgothic.ttc|2|400|400|100|100|normal|MS-PGothic|256|220|36|0|115|174|-17|19|66|13
F|MS UI Gothic
f|msgothic.ttc|1|400|400|100|100|normal|MS-UIGothic|256|220|36|0|115|174|-17|19|66|13
F|MV Boli
f|mvboli.ttf|0|400|400|100|100|normal|MVBoli|2048|2333|967|0|825|1464|-340|100|430|102
F|Malgun Gothic
f|malgun.ttf|0|400|400|100|100|normal|MalgunGothic|2048|2229|495|0|1050|1471|-400|119|627|102
f|malgunbd.ttf|0|700|700|100|100|normal|MalgunGothicBold|2048|2229|495|0|1050|1470|-400|119|627|102
f|malgunsl.ttf|0|300|300|100|100|normal|MalgunGothic-Semilight|2048|2229|495|0|1051|1471|-400|119|466|119
F|Malgun Gothic Semilight
f|malgunsl.ttf|0|300|300|100|100|normal|MalgunGothic-Semilight|2048|2229|495|0|1051|1471|-400|119|466|119
F|Marlett
f|marlett.ttf|0|500|500|100|100|normal|Marlett|2048|2048|0|0|0|0|0|0|0|0
F|Microsoft Himalaya
f|himalaya.ttf|0|400|400|100|100|normal|MicrosoftHimalaya|2048|1212|836|0|614|909|-51|102|330|110
F|Microsoft JhengHei
f|msjh.ttc|0|400|400|100|100|normal|MicrosoftJhengHeiRegular|2048|2203|521|0|1106|1549|-178|119|512|102
f|msjhbd.ttc|0|700|700|100|100|normal|MicrosoftJhengHeiBold|2048|2203|521|0|1106|1549|-178|119|512|102
f|msjhl.ttc|0|290|290|100|100|normal|MicrosoftJhengHeiLight|2048|2203|521|0|1106|1549|-178|119|512|102
F|Microsoft JhengHei Light
f|msjhl.ttc|0|290|290|100|100|normal|MicrosoftJhengHeiLight|2048|2203|521|0|1106|1549|-178|119|512|102
F|Microsoft JhengHei UI
f|msjh.ttc|1|400|400|100|100|normal|MicrosoftJhengHeiUIRegular|2048|2080|521|0|1106|1549|-178|119|512|102
f|msjhbd.ttc|1|700|700|100|100|normal|MicrosoftJhengHeiUIBold|2048|2080|521|0|1106|1549|-178|119|512|102
f|msjhl.ttc|1|290|290|100|100|normal|MicrosoftJhengHeiUILight|2048|2080|521|0|1106|1549|-178|119|512|102
F|Microsoft JhengHei UI Light
f|msjhl.ttc|1|290|290|100|100|normal|MicrosoftJhengHeiUILight|2048|2080|521|0|1106|1549|-178|119|512|102
F|Microsoft New Tai Lue
f|ntailu.ttf|0|400|400|100|100|normal|MicrosoftNewTaiLue|2048|1899|780|0|1024|1434|-179|119|452|119
f|ntailub.ttf|0|700|700|100|100|normal|MicrosoftNewTaiLue-Bold|2048|1899|780|0|1024|1434|-178|119|452|119
F|Microsoft PhagsPa
f|phagspa.ttf|0|400|400|100|100|normal|MicrosoftPhagsPa|2048|2138|482|0|1024|1434|-100|200|530|102
f|phagspab.ttf|0|700|700|100|100|normal|MicrosoftPhagsPa-Bold|2048|2138|482|0|1024|1434|-100|200|530|102
F|Microsoft Sans Serif
f|micross.ttf|0|400|400|100|100|normal|MicrosoftSansSerif|2048|1888|430|0|1061|1466|-220|102|530|102
F|Microsoft Tai Le
f|taile.ttf|0|400|400|100|100|normal|MicrosoftTaiLe|2048|1899|705|0|1024|1434|-178|119|452|119
f|taileb.ttf|0|700|700|100|100|normal|MicrosoftTaiLe-Bold|2048|1899|705|0|1024|1434|-178|119|452|119
F|Microsoft YaHei
f|msyh.ttc|0|400|400|100|100|normal|MicrosoftYaHei|2048|2167|536|0|1106|1549|-178|129|655|102
f|msyhbd.ttc|0|700|700|100|100|normal|MicrosoftYaHei-Bold|2048|2167|536|0|1106|1549|-407|129|655|102
f|msyhl.ttc|0|290|290|100|100|normal|MicrosoftYaHeiLight|2048|2080|536|108|1106|1549|-178|129|530|102
F|Microsoft YaHei Light
f|msyhl.ttc|0|290|290|100|100|normal|MicrosoftYaHeiLight|2048|2080|536|108|1106|1549|-178|129|530|102
F|Microsoft YaHei UI
f|msyh.ttc|1|400|400|100|100|normal|MicrosoftYaHeiUI|2048|2080|521|0|1106|1549|-178|129|655|102
f|msyhbd.ttc|1|700|700|100|100|normal|MicrosoftYaHeiUI-Bold|2048|2080|521|0|1106|1549|-407|129|655|102
f|msyhl.ttc|1|290|290|100|100|normal|MicrosoftYaHeiUILight|2048|2167|521|0|1106|1549|-178|129|530|102
F|Microsoft YaHei UI Light
f|msyhl.ttc|1|290|290|100|100|normal|MicrosoftYaHeiUILight|2048|2167|521|0|1106|1549|-178|129|530|102
F|Microsoft Yi Baiti
f|msyi.ttf|0|400|400|100|100|normal|Microsoft-Yi-Baiti|2048|1760|290|53|779|1104|6|102|512|102
F|MingLiU-ExtB
f|mingliub.ttc|0|400|400|100|100|normal|MingLiU-ExtB|1024|820|204|204|440|675|-110|50|260|51
F|MingLiU_HKSCS-ExtB
f|mingliub.ttc|2|400|400|100|100|normal|Ming-Lt-HKSCS-ExtB|1024|820|204|204|440|675|-110|50|260|51
F|MingLiU_MSCS-ExtB
f|mingliub.ttc|3|400|400|100|100|normal|Ming-Lt-MSCS-ExtB|1024|820|204|204|440|675|-110|50|260|51
F|Mongolian Baiti
f|monbaiti.ttf|0|400|400|100|100|normal|MongolianBaiti|2048|1729|449|184|875|1480|-304|96|512|88
F|Myanmar Text
f|mmrtext.ttf|0|400|400|100|100|normal|MyanmarText|2048|2122|1689|0|1026|1434|-178|119|530|102
f|mmrtextb.ttf|0|700|700|100|100|normal|MyanmarText-Bold|2048|2210|1689|0|1024|1434|-178|119|530|102
F|NSimSun
f|simsun.ttc|1|400|400|100|100|normal|NSimSun|256|220|36|36|116|175|-22|12|65|12
F|Nirmala Text
f|Nirmala.ttc|3|400|400|100|100|normal|NirmalaText|2048|1589|459|1766|1024|1434|-178|72|530|102
f|Nirmala.ttc|4|700|700|100|100|normal|NirmalaText-Bold|2048|1589|459|1766|1024|1434|-178|72|530|102
f|Nirmala.ttc|5|350|350|100|100|normal|NirmalaText-Semilight|2048|1589|459|1766|1024|1437|-178|72|530|102
F|Nirmala Text Semilight
f|Nirmala.ttc|5|350|350|100|100|normal|NirmalaText-Semilight|2048|1589|459|1766|1024|1437|-178|72|530|102
F|Nirmala UI
f|Nirmala.ttc|0|400|400|100|100|normal|NirmalaUI|2048|2210|514|0|1024|1434|-178|72|530|102
f|Nirmala.ttc|1|700|700|100|100|normal|NirmalaUI-Bold|2048|2210|514|0|1024|1434|-178|72|530|102
f|Nirmala.ttc|2|350|350|100|100|normal|NirmalaUI-Semilight|2048|2210|514|0|1024|1437|-178|72|530|102
F|Nirmala UI Semilight
f|Nirmala.ttc|2|350|350|100|100|normal|NirmalaUI-Semilight|2048|2210|514|0|1024|1437|-178|72|530|102
F|PMingLiU-ExtB
f|mingliub.ttc|1|400|400|100|100|normal|PMingLiU-ExtB|1024|820|204|204|440|675|-110|50|260|51
F|Palatino Linotype
f|pala.ttf|0|400|400|100|100|normal|PalatinoLinotype-Roman|2048|2150|613|0|1062|1466|-208|120|530|120
f|palab.ttf|0|700|700|100|100|normal|PalatinoLinotype-Bold|2048|2150|613|0|1062|1466|-208|120|530|122
f|palabi.ttf|0|700|700|100|100|italic|PalatinoLinotype-BoldItalic|2048|2150|613|0|1062|1466|-256|103|530|120
f|palai.ttf|0|400|400|100|100|italic|PalatinoLinotype-Italic|2048|2150|613|0|1062|1466|-208|120|530|120
F|Sans Serif Collection
f|SansSerifCollection.ttf|0|400|400|100|100|normal|SansSerifCollection|1000|1621|1030|0|683|964|-100|50|322|50
F|Segoe Fluent Icons
f|SegoeIcons.ttf|0|400|400|100|100|normal|SegoeFluentIcons|2048|2048|0|0|1024|2048|-75|50|530|102
F|Segoe MDL2 Assets
f|segmdl2.ttf|0|400|400|100|100|normal|SegoeMDL2Assets|2048|2048|0|0|1024|2048|-178|119|530|102
F|Segoe Print
f|segoepr.ttf|0|400|400|100|100|normal|SegoePrint|2048|2555|1014|46|1020|1392|-133|143|612|102
f|segoeprb.ttf|0|700|700|100|100|normal|SegoePrint-Bold|2048|2555|1014|46|1037|1394|-154|102|620|102
F|Segoe Script
f|segoesc.ttf|0|400|400|100|100|normal|SegoeScript|2048|2230|1014|0|1050|1379|-133|143|627|102
f|segoescb.ttf|0|700|700|100|100|normal|SegoeScript-Bold|2048|2230|1014|45|1065|1394|-133|143|634|102
F|Segoe UI
f|segoeui.ttf|0|400|400|100|100|normal|SegoeUI|2048|2210|514|0|1024|1434|-178|119|530|102
f|segoeuib.ttf|0|700|700|100|100|normal|SegoeUI-Bold|2048|2210|514|0|1024|1434|-178|119|530|102
f|segoeuii.ttf|0|400|400|100|100|italic|SegoeUI-Italic|2048|2210|514|0|1024|1434|-178|119|530|102
f|segoeuil.ttf|0|300|300|100|100|normal|SegoeUI-Light|2048|2210|514|0|1024|1434|-178|119|530|102
f|segoeuisl.ttf|0|350|350|100|100|normal|SegoeUI-Semilight|2048|2210|514|0|1024|1434|-178|119|530|102
f|segoeuiz.ttf|0|700|700|100|100|italic|SegoeUI-BoldItalic|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguibl.ttf|0|900|900|100|100|normal|SegoeUIBlack|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguibli.ttf|0|900|900|100|100|italic|SegoeUIBlack-Italic|2048|2210|514|0|1024|1434|-178|119|512|102
f|seguili.ttf|0|300|300|100|100|italic|SegoeUI-LightItalic|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguisb.ttf|0|600|600|100|100|normal|SegoeUI-Semibold|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguisbi.ttf|0|600|600|100|100|italic|SegoeUI-SemiboldItalic|2048|2210|514|9|1024|1434|-178|119|530|102
f|seguisli.ttf|0|350|350|100|100|italic|SegoeUI-SemilightItalic|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Black
f|seguibl.ttf|0|900|900|100|100|normal|SegoeUIBlack|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguibli.ttf|0|900|900|100|100|italic|SegoeUIBlack-Italic|2048|2210|514|0|1024|1434|-178|119|512|102
F|Segoe UI Emoji
f|seguiemj.ttf|0|400|400|100|100|normal|SegoeUIEmoji|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Historic
f|seguihis.ttf|0|400|400|100|100|normal|SegoeUIHistoric|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Light
f|segoeuil.ttf|0|300|300|100|100|normal|SegoeUI-Light|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguili.ttf|0|300|300|100|100|italic|SegoeUI-LightItalic|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Semibold
f|seguisb.ttf|0|600|600|100|100|normal|SegoeUI-Semibold|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguisbi.ttf|0|600|600|100|100|italic|SegoeUI-SemiboldItalic|2048|2210|514|9|1024|1434|-178|119|530|102
F|Segoe UI Semilight
f|segoeuisl.ttf|0|350|350|100|100|normal|SegoeUI-Semilight|2048|2210|514|0|1024|1434|-178|119|530|102
f|seguisli.ttf|0|350|350|100|100|italic|SegoeUI-SemilightItalic|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Symbol
f|seguisym.ttf|0|400|400|100|100|normal|SegoeUISymbol|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Variable Display
f|SegUIVar.ttf|0|300|300|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|350|350|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|400|400|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|600|600|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|700|700|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Variable Small
f|SegUIVar.ttf|0|300|300|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|350|350|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|400|400|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|600|600|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|700|700|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
F|Segoe UI Variable Text
f|SegUIVar.ttf|0|300|300|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|350|350|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|400|400|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|600|600|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
f|SegUIVar.ttf|0|700|700|100|100|normal|SegoeUIVariable|2048|2210|514|0|1024|1434|-178|119|530|102
F|SimSun
f|simsun.ttc|0|400|400|100|100|normal|SimSun|256|220|36|36|116|175|-22|12|65|12
F|SimSun-ExtB
f|simsunb.ttf|0|400|400|100|100|normal|SimSun-ExtB|256|220|36|0|0|0|-18|12|65|12
F|SimSun-ExtG
f|SimsunExtG.ttf|0|400|400|100|100|normal|SimSun-ExtG|256|220|36|0|117|176|-25|15|65|12
F|Sitka Banner
f|SitkaVF-Italic.ttf|0|400|400|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|600|600|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|700|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF.ttf|0|400|400|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|600|600|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|700|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
F|Sitka Display
f|SitkaVF-Italic.ttf|0|400|400|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|600|600|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|700|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF.ttf|0|400|400|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|600|600|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|700|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
F|Sitka Heading
f|SitkaVF-Italic.ttf|0|400|400|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|600|600|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|700|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF.ttf|0|400|400|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|600|600|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|700|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
F|Sitka Small
f|SitkaVF-Italic.ttf|0|400|400|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|600|600|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|700|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF.ttf|0|400|400|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|600|600|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|700|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
F|Sitka Subheading
f|SitkaVF-Italic.ttf|0|400|400|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|600|600|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|700|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF.ttf|0|400|400|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|600|600|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|700|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
F|Sitka Text
f|SitkaVF-Italic.ttf|0|400|400|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|600|600|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF-Italic.ttf|0|700|700|100|100|italic|SitkaTextItalic|2250|1703|547|563|1134|1484|-162|106|562|112
f|SitkaVF.ttf|0|400|400|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|600|600|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
f|SitkaVF.ttf|0|700|700|100|100|normal|SitkaText|2250|1703|547|563|1076|1434|-154|102|562|112
F|Sylfaen
f|sylfaen.ttf|0|400|400|100|100|normal|Sylfaen|2048|2062|635|0|889|1378|-184|95|530|102
F|Symbol
f|symbol.ttf|0|400|400|100|100|normal|SymbolMT|2048|2059|450|0|0|0|-223|100|530|102
F|Tahoma
f|tahoma.ttf|0|400|400|100|100|normal|Tahoma|2048|2049|423|0|1117|1489|-170|130|689|130
f|tahomabd.ttf|0|700|700|100|100|normal|Tahoma-Bold|2048|2049|423|0|1123|1489|-144|201|689|201
F|Times New Roman
f|times.ttf|0|400|400|100|100|normal|TimesNewRomanPSMT|2048|1825|443|87|916|1356|-223|100|530|102
f|timesbd.ttf|0|700|700|100|100|normal|TimesNewRomanPS-BoldMT|2048|1825|443|87|935|1356|-223|195|530|102
f|timesbi.ttf|0|700|700|100|100|italic|TimesNewRomanPS-BoldItalicMT|2048|1825|443|87|899|1356|-223|195|530|102
f|timesi.ttf|0|400|400|100|100|italic|TimesNewRomanPS-ItalicMT|2048|1825|443|87|881|1356|-223|100|530|102
F|Trebuchet MS
f|trebuc.ttf|0|400|400|100|100|normal|TrebuchetMS|2048|1923|455|0|1071|1465|-261|127|530|127
f|trebucbd.ttf|0|700|700|100|100|normal|TrebuchetMS-Bold|2048|1923|455|0|1071|1465|-261|200|530|200
f|trebucbi.ttf|0|700|700|100|100|italic|Trebuchet-BoldItalic|2048|1923|455|0|1071|1465|-261|200|435|200
f|trebucit.ttf|0|400|400|100|100|italic|TrebuchetMS-Italic|2048|1923|455|0|1071|1465|-261|127|530|127
F|Twemoji Mozilla
f|TwemojiMozilla.ttf|0|400|400|100|100|normal|TwemojiMozilla|512|448|64|46|0|0|-37|25|132|25
F|Verdana
f|verdana.ttf|0|400|400|100|100|normal|Verdana|2048|2059|430|0|1117|1489|-180|120|679|120
f|verdanab.ttf|0|700|700|100|100|normal|Verdana-Bold|2048|2059|430|0|1123|1489|-139|211|773|211
f|verdanai.ttf|0|400|400|100|100|italic|Verdana-Italic|2048|2059|430|0|1117|1489|-180|120|679|120
f|verdanaz.ttf|0|700|700|100|100|italic|Verdana-BoldItalic|2048|2059|430|0|1123|1489|-139|211|773|211
F|Webdings
f|webdings.ttf|0|400|400|100|100|normal|Webdings|2048|1638|410|0|0|0|-273|100|530|100
F|Wingdings
f|wingding.ttf|0|400|400|100|100|normal|Wingdings-Regular|2048|1841|432|0|0|0|-200|100|800|100
F|Yu Gothic
f|YuGothB.ttc|0|700|700|100|100|normal|YuGothic-Bold|2048|2024|612|645|1120|1585|-205|104|858|94
f|YuGothL.ttc|0|300|300|100|100|normal|YuGothic-Light|2048|2026|610|645|1063|1544|-205|104|858|94
f|YuGothM.ttc|0|500|500|100|100|normal|YuGothic-Medium|2048|2028|608|645|1117|1581|-205|104|858|94
f|YuGothR.ttc|0|400|400|100|100|normal|YuGothic-Regular|2048|2017|619|645|1069|1538|-205|104|858|94
F|Yu Gothic Light
f|YuGothL.ttc|0|300|300|100|100|normal|YuGothic-Light|2048|2026|610|645|1063|1544|-205|104|858|94
F|Yu Gothic Medium
f|YuGothM.ttc|0|500|500|100|100|normal|YuGothic-Medium|2048|2028|608|645|1117|1581|-205|104|858|94
F|Yu Gothic UI
f|YuGothB.ttc|1|700|700|100|100|normal|YuGothicUI-Bold|2048|2210|514|0|1120|1585|-205|104|858|94
f|YuGothB.ttc|2|600|600|100|100|normal|YuGothicUI-Semibold|2048|2210|514|0|1120|1585|-205|104|858|94
f|YuGothL.ttc|1|300|300|100|100|normal|YuGothicUI-Light|2048|2210|514|0|1024|1434|-205|104|858|94
f|YuGothM.ttc|1|400|400|100|100|normal|YuGothicUI-Regular|2048|2210|514|0|1117|1581|-205|104|858|94
f|YuGothR.ttc|1|350|350|100|100|normal|YuGothicUI-Semilight|2048|2210|514|0|1069|1538|-205|104|858|94
F|Yu Gothic UI Light
f|YuGothL.ttc|1|300|300|100|100|normal|YuGothicUI-Light|2048|2210|514|0|1024|1434|-205|104|858|94
F|Yu Gothic UI Semibold
f|YuGothB.ttc|2|600|600|100|100|normal|YuGothicUI-Semibold|2048|2210|514|0|1120|1585|-205|104|858|94
F|Yu Gothic UI Semilight
f|YuGothR.ttc|1|350|350|100|100|normal|YuGothicUI-Semilight|2048|2210|514|0|1069|1538|-205|104|858|94
"""


# ── the profile ────────────────────────────────────────────────────────────
#
# Every field is drawn from a table of `data/`, derived from other fields, or a constant with its source, and says so
# where it is declared (`declare`). The registry read from these declarations orders the computation, names the keys
# a pin may set and builds the profile.

def _render_noise_seed(value: object) -> object:
    """A render-noise seed, refused when the engine would not read it as one: `zoom.stealth.fpp.hw_seed` is an int32,
    and 0 is its off-switch (maxTouchPoints, pointer and hover)."""
    if type(value) is int and not 0 < value < 2**31:
        raise ValueError(f"the render-noise seed {value!r} is not from 1 to 2**31 - 1: the engine reads 0 as spoofing "
                         "off, and the pref is an int32")
    return value


def _render_noise_seed_of(seed: int) -> int:
    return draw(seed, "webgl.render_noise_seed") % (2**31 - 1) + 1


def _whole_width(width: int) -> int:
    return width


def _taskbar_in_device_pixels(taskbar_px: int, dpr: float) -> int:
    """The taskbar is `taskbar_px` CSS pixels (48 on Windows 11 at every scale), rounded half up to device pixels."""
    return int(taskbar_px * dpr + 0.5)


def _above_the_taskbar(height: int, taskbar_px: int, dpr: float) -> int:
    """The height of the work area in device pixels: the screen's, less the taskbar at the scale."""
    return height - _taskbar_in_device_pixels(taskbar_px, dpr)


def _screen_tier(width: int, height: int) -> str:
    if height > 0 and width / height > 2.1:
        return "ultrawide"
    for tier, widest in (("1080p", 1920), ("1440p", 2560), ("2160p", 3840)):
        if width <= widest:
            return tier
    return "ultrawide"


def _rendering_mode(value: int) -> int:
    """DWRITE_RENDERING_MODE_NATURAL_SYMMETRIC is refused: measured against retail, it does not match it (page-05)."""
    if value == 5:
        raise ValueError("font.cleartype_rendering_mode cannot be 5, NATURAL_SYMMETRIC (page-05)")
    return value


def _text_quality(value: int) -> int:
    if value not in SYSTEM_TEXT_QUALITIES:
        raise ValueError("font.system_text_quality must be one of %s, not %r" % (SYSTEM_TEXT_QUALITIES, value))
    return value


_SYSTEM_FONTS_SOURCE = "data/retail/system_fonts.json (R32 of captures/pinned.json)"
_UNTUNED = "an untuned Windows machine, measured on retail Firefox 151 ([B361])"
_FIREFOX_159 = "on in Firefox 159 (StaticPrefList.yaml)"
_RETAIL_DESKTOP = "retail Firefox 151 on Windows 11, measured 2026-10-17 (28-valori-dell-host.md, group A)"


def _panel(panel: "Panel") -> "Panel":
    """The record of a screen, whole: the scale is one Windows offers on a panel of that size."""
    check_panel(panel.width, panel.height, panel.dpr)
    return panel


#: The renderers and the devices of `win_gfx_devices.json` (retail Firefox 159): the GPUs a page can read, and the
#: vendor each renderer names in its own text ("ANGLE (<vendor>, ...").
_RENDERERS = tuple(_gfx_devices())
_VENDORS = tuple(sorted({"Google Inc. (%s)" % r.split("(", 1)[1].split(",", 1)[0] for r in _RENDERERS}))
_DEVICE_LABELS = tuple(sorted({d["label"] for devices in _gfx_devices().values() for d in devices}))
#: A pref is an int32: the bounds of a value that no narrower fact bounds, where an invariant (`_invariants.py`) holds
#: the narrower one.
_INT32 = between(-2**31, 2**31 - 1, source="a pref is an int32")
#: A yes-or-no setting.
_FLAG = one_of(True, False, source="a yes-or-no setting")
#: A line of the declared text of a font, a palette or a list of voices: `|` separates the fields of a record.
_NAME = r"[^\n|]+"


@dataclass(frozen=True)
class Persona:
    """The vendor and the renderer a page reads of one GPU: one option of `gpu_personas`."""
    vendor: str
    renderer: str


@dataclass(frozen=True)
class Panel:
    """A screen in device pixels with the scale Windows gives it: one option of `screens`."""
    width: int
    height: int
    dpr: float


@dataclass(frozen=True, kw_only=True)
class GPUProfile:
    """The GPU a page reads: a persona and the real device behind it."""
    #: The persona: the vendor and renderer strings a page reads, one value. Its WebGL parameters come with it
    #: (`_webgl_personas.persona_for`). It is pinned through its two parts.
    persona: Persona = drawn("gpu_personas", pref=False)
    vendor: str = part("gpu.persona", domain=one_of(*_VENDORS, source='the vendor each renderer of win_gfx_devices.json names (retail Firefox 159)'))
    renderer: str = part("gpu.persona", domain=one_of(*_RENDERERS, source='the renderers of win_gfx_devices.json (retail Firefox 159)'))
    #: The real device behind the renderer's bucket, a label of win_gfx_devices.json, whose blocklist outcomes the
    #: engine declares.
    device: str = drawn("gpu_devices", parents=("gpu.renderer",), domain=one_of(*_DEVICE_LABELS, source='the devices of win_gfx_devices.json (retail Firefox 159)'))


def _css_pixels(device: int, dpr: float) -> int:
    """Device pixels to CSS pixels as a page reads them: by the scale it lives (60 / app units per device pixel), not by
    the scale Windows names (`window_frame.css_of_device`)."""
    return css_of_device(device, dpr)


def _frame_at(dpr: float, width: int, height: int) -> "WindowFrame":
    """The window frame at this scale, in device pixels. Refuses a scale Windows does not offer: the domain is finite
    and known (engine rule 2), and a frame interpolated between two scales is a frame no Windows machine draws."""
    try:
        frame: WindowFrame = WINDOW_FRAME_BY_DPR[dpr]
    except KeyError:
        raise ValueError(
            "Windows does not offer the display scale %r: the scales it "
            "offers are %s (constants.WINDOW_FRAME_BY_DPR)"
            % (dpr, ", ".join(str(k) for k in WINDOW_FRAME_BY_DPR))
        ) from None
    if not offers_scale(dpr, width, height):
        raise ValueError(
            "Windows does not offer %d%% on a %dx%d screen: it keeps at "
            "least 800x600 effective pixels, so this screen offers up to "
            "%d%% (window_frame.max_offered_scale)"
            % (round(dpr * 100), width, height, max_offered_scale(width, height)))
    return frame


def _content_area(width: int, height: int, dpr: float, taskbar_px: int) -> Tuple[int, int]:
    """The content area of the maximized window of a screen, in CSS pixels: the work area's full width, and its height
    minus the UI above the content. The one derivation of `ScreenProfile.viewport`, which is also what the generator
    reads to keep the screens that hold the viewport a client asks for."""
    frame = _frame_at(dpr, width, height)
    avail = _above_the_taskbar(height, taskbar_px, dpr)
    return (_css_pixels(width, dpr),
            _css_pixels(avail - declared_maximized_ui(frame, _css_pixels(avail, dpr)), dpr))


def _panel_content_area(panel: "Panel", taskbar_px: int) -> Tuple[int, int]:
    """The content area of a panel at its scale (`_content_area`), read by the generator for each screen of the table."""
    return _content_area(panel.width, panel.height, panel.dpr, taskbar_px)


@dataclass(frozen=True, kw_only=True)
class ScreenProfile:
    """The screen in device pixels: the panel, its scale and the taskbar.

    A page reads CSS pixels, the panel divided by the scale it lives as Windows Firefox divides it (retail 151,
    2026-10-08: a 2048x1280 panel reports 1638x1024 at 125%; retail 159, r14: a 1600x1200 panel reports 907x680 at
    175%, where the scale a page lives is 60 / 34 = 1.7647, not 1.75), and every CSS size is derived here and nowhere
    else.
    """
    #: The panel and its scale, one value: an option of the table is a screen that exists. Nothing public crosses the
    #: screen with the GPU, so it is drawn on its own. It is pinned through its three parts, and a pin of some of
    #: them keeps the screens that agree.
    panel: Panel = drawn("screens", pref=False, check=_panel,
                         content=Content(_panel_content_area, reads=("screen.taskbar_px",)))
    #: The long side of a screen Windows runs is at least 800 and the short side at least 600
    #: (`window_frame.MIN_EFFECTIVE_LONG_SIDE`), and a Direct3D 11 texture, so a framebuffer, is at most 16384.
    width: int = part("screen.panel", domain=between(800, 16384, source='window_frame.MIN_EFFECTIVE_LONG_SIDE; the largest Direct3D 11 texture'))
    height: int = part("screen.panel", domain=between(600, 16384, source='window_frame.MIN_EFFECTIVE_SHORT_SIDE; the largest Direct3D 11 texture'))
    #: The work area: the whole width, and the height down to the taskbar. No pref reads them; the engine derives the
    #: available rectangle from the width, the height and the taskbar.
    avail_width: int = derived(_whole_width, parents=("screen.width",), source="the work area takes the whole width",
                               pref=False)
    avail_height: int = derived(_above_the_taskbar, parents=("screen.height", "screen.taskbar_px", "screen.dpr"),
                                source="the work area ends at the taskbar, at the scale", pref=False)
    dpr: float = part("screen.panel", domain=one_of(*WINDOWS_SCALES, source='the scales Windows offers (window_frame.WINDOWS_SCALE_PERCENTS)'))
    #: "1080p", "1440p", "2160p" or "ultrawide", a label of the panel. No pref reads it.
    tier: str = derived(_screen_tier, parents=("screen.width", "screen.height"),
                        source="the width of the panel and its aspect", pref=False)
    #: The cadence of requestAnimationFrame, emitted as layout.frame_rate, which otherwise follows the host's display.
    refresh_hz: int = constant(SCREEN_REFRESH_HZ,
                               source="an office monitor: no distribution of Windows refresh rates is measured",
                               domain=between(24, 1000, source='our limit on the pin: outside it a page times animation frames that no monitor makes'))
    #: The colour depth nsScreen::PixelDepth reports, which otherwise reads the panel.
    color_depth: int = constant(SCREEN_COLOR_DEPTH, source="every ordinary Windows desktop", domain=one_of(24, 30, source='8 or 10 bits a channel, the depths a Windows desktop composes'))
    #: How much shorter availHeight is than height, in CSS pixels, at every scale.
    taskbar_px: int = constant(TASKBAR_PX, source="the Windows 11 taskbar, retail Firefox 151 (constants.TASKBAR_PX)",
                               domain=between(0, 200, source='our limit on the pin: above it the work area of a small screen is mostly taskbar, which Windows 11 does not draw'))

    def _css(self, device: int) -> int:
        """Device pixels to CSS pixels, rounded as Gecko rounds them."""
        return _css_pixels(device, self.dpr)

    @property
    def css_width(self) -> int:
        """`screen.width` as a page reads it."""
        return self._css(self.width)

    @property
    def css_height(self) -> int:
        """`screen.height` as a page reads it."""
        return self._css(self.height)

    @property
    def frame(self) -> "WindowFrame":
        """The window frame at this scale, in device pixels. Refuses a scale
        Windows does not offer: the domain is finite and known (engine rule 2),
        and a frame interpolated between two scales is a frame no Windows
        machine draws."""
        return _frame_at(self.dpr, self.width, self.height)

    @property
    def device_width(self) -> int:
        """The screen's width in device pixels: the whole panel."""
        return self.width

    @property
    def device_height(self) -> int:
        """The screen's height in device pixels: the whole panel."""
        return self.height

    @property
    def taskbar_device(self) -> int:
        """The taskbar's height in device pixels: 48 CSS at every scale
        (measured on retail 151), so 60 device pixels at 125%."""
        return _taskbar_in_device_pixels(self.taskbar_px, self.dpr)

    @property
    def avail_device_width(self) -> int:
        """The work area's width in device pixels: the whole screen."""
        return self.device_width

    @property
    def avail_device_height(self) -> int:
        """The work area's height in device pixels: the screen minus the
        taskbar at the scale, by the function the field `avail_height` is derived with (no pref reads that field: the
        engine is given this)."""
        return _above_the_taskbar(self.device_height, self.taskbar_px, self.dpr)

    @property
    def css_avail_height(self) -> int:
        """`screen.availHeight` as a page reads it."""
        return self._css(self.avail_device_height)

    @property
    def viewport(self) -> Tuple[int, int]:
        """The content area of the maximized window, in CSS pixels: the work
        area's full width, and its height minus the UI above the content."""
        return _content_area(self.width, self.height, self.dpr, self.taskbar_px)

#: How many times of the later calls a seed declares, for a call the engine answers itself after the time the declared
#: machine would take: at each call it takes one of them at random (gfx/thebes/StealthDeclaredTimes.h).
_LATER_CALLS = 16


def _later_times(table: str) -> Tuple[Option, ...]:
    """The measured times of the later calls, data/machine/<table>.json, as the options of hardware.<table>."""
    return options_of("hardware." + table, ((row["ms"], row["calls"]) for row in read(table)["times"]))


def _later_draws(seed: int, table: str, times: Tuple[Option, ...]) -> Tuple[int, ...]:
    """A draw each, in a stream of its own, over the measured times."""
    return tuple(cast(int, pick_option(seed, "hardware.%s.%d" % (table, i), times)) for i in range(_LATER_CALLS))


_UVPAA_LATER_TIMES = _later_times("uvpaa_ms")
_SPEECH_LATER_TIMES = _later_times("speech_available_ms")


def _uvpaa_later_ms(seed: int, platform_authenticator: bool) -> Tuple[int, ...]:
    """None without Windows Hello."""
    return _later_draws(seed, "uvpaa_ms", _UVPAA_LATER_TIMES) if platform_authenticator else ()


def _speech_later_ms(seed: int) -> Tuple[int, ...]:
    return _later_draws(seed, "speech_available_ms", _SPEECH_LATER_TIMES)


def _volume_kib(quota_mb: int, size_gb: int, reserved_mib: int) -> int:
    """The KiB of the system volume. At the cap of the quota it is that of a GPT disk of `size_gb`: partitions aligned to
    1 MiB after the first MiB, and a volume one 4096-byte sector under its partition. Another quota is the one a volume
    of ten times its size gives: Firefox answers a tenth of the volume (half is the storage limit, a fifth of it one
    site's)."""
    if quota_mb != STORAGE_QUOTA_MB:
        return quota_mb * 10 * 1024
    disk = (97696368 + 1953504 * (size_gb - 50)) * 512
    partition_mib = (disk - 33 * 512) // (1 << 20) - 1 - reserved_mib
    return partition_mib * 1024 - 4


@dataclass(frozen=True, kw_only=True)
class HardwareProfile:
    #: The family of the machine's processor: the processors that carry one integrated GPU family, named as a public
    #: database of GPU families names that GPU family. With an integrated GPU it is the family of that GPU; with a card
    #: it is drawn on its own.
    #: No pref reads it.
    cpu_family: str = drawn("cpu_families", parents=("gpu.device",), pref=False)
    #: navigator.hardwareConcurrency: a thread count of the processors of the family.
    concurrency: int = drawn("threads", parents=("hardware.cpu_family",), domain=between(1, 128, source='dom.maxHardwareConcurrency, the most Firefox answers (StaticPrefList.yaml:6065)'))
    #: navigator.storage.estimate().quota, in MB.
    storage_quota_mb: int = constant(STORAGE_QUOTA_MB, source="data/retail/storage_quota.json (R37)", domain=_INT32)
    #: The size the system disk is sold with, in GB.
    disk_size_gb: int = drawn("disk_sizes", pref=False, domain=one_of(128, 256, 512, 1000, 1024, 2000, source="the sizes of disk_sizes.json"))
    #: What the EFI, reserved and recovery partitions take of the disk, in MiB.
    disk_reserved_mib: int = drawn("disk_reserved", pref=False, domain=between(616, 1376, source="the partitions of disk_reserved.json"))
    #: The size of the volume that holds the profile, in KiB: what Firefox asks Windows for, and starts every storage
    #: limit from (GetTemporaryStorageLimit, dom/quota/ActorsParent.cpp).
    disk_capacity_kib: int = derived(_volume_kib, parents=("hardware.storage_quota_mb", "hardware.disk_size_gb", "hardware.disk_reserved_mib"),
                                     source="the sectors of a disk of that size (IDEMA LBA1-03), less the partitions "
                                            "beside the volume and one 4096-byte sector", domain=_INT32)
    #: navigator.maxTouchPoints: a desktop Windows machine reports 0, and no share of touchscreens is measured.
    max_touch_points: int = constant(0, source="a desktop Windows machine", domain=between(0, 255, source='our limit on the pin: a desktop reports 0, and a number above it is a digitizer that no PC has'))
    #: PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable(): Windows Hello set up on the machine. The
    #: parent is the declared Windows version; the table holds the formula.
    platform_authenticator: bool = drawn("platform_authenticator", parents=("windows_version",), domain=_FLAG)
    #: How long that answer takes, in ms: the first call of a session, then each later one one of these, at random.
    #: The engine waits as long before it answers; 0 and no time, no wait, on a machine without Windows Hello.
    #: scripts/tables/uvpaa_time.py.
    uvpaa_first_ms: int = drawn("uvpaa_first_ms", parents=("hardware.platform_authenticator",), domain=between(0, 60000, source="our limit on the pin: beyond a minute a page's call looks as if it never answered"))
    uvpaa_ms: Tuple[int, ...] = derived(_uvpaa_later_ms, parents=("seed", "hardware.platform_authenticator"),
                                        source="sixteen draws from the measured times of the later calls (data/machine/uvpaa_ms.json)",
                                        domain=between(0, 60000, source="our limit on the pin: beyond a minute a page's call looks as if it never answered"))
    #: How long SpeechRecognition.available({processLocally: true}) takes when the engine answers it itself, while a
    #: context has a proxy of its own: the first call of a browser, then each later one one of these, at random. The
    #: times of a HEAD to Mozilla's model hub from a home line. scripts/tables/speech_available_time.py.
    speech_available_first_ms: int = drawn("speech_available_first_ms", domain=between(0, 60000, source="our limit on the pin: beyond a minute a page's call looks as if it never answered"))
    speech_available_ms: Tuple[int, ...] = derived(_speech_later_ms, parents=("seed",),
                                        source="sixteen draws from the measured times of a HEAD on an open connection (data/machine/speech_available_ms.json)",
                                        domain=between(0, 60000, source="our limit on the pin: beyond a minute a page's call looks as if it never answered"))
    #: The speechSynthesis voices, "name|lang|default|localService" records. Empty is the voices of the session's
    #: language (`voices_for`), which only the prefs composition knows; a pin names a list instead.
    voices: str = constant("", source="voices_for, from data/retail/voices.json (R36)",
                           domain=matching(r"(?:%s\|[^,|]*\|[01]\|[01](?:,%s\|[^,|]*\|[01]\|[01])*)?" % ("[^,|]+", "[^,|]+"),
                                           source="the records voices_for writes, which the prefs composition splits"))
    #: One fake audio input and one fake video input, on every host (media.navigator.streams.fake).
    fake_media_devices: bool = constant(FAKE_MEDIA_DEVICES, source="the pair every host answers with",
                                        domain=_FLAG)
    #: How long the session's first enumerateDevices() takes, in ms, with the fake devices ([B300]).
    media_enumeration_ms: int = drawn("media_enumeration_ms", domain=between(0, 60000, source="our limit on the pin: beyond a minute a page's enumerateDevices() looks as if it never answered"))
    #: Cookies, localStorage, sessionStorage and indexedDB all work, as on a desktop Firefox.
    storage_enabled: bool = constant(STORAGE_ENABLED, source="a desktop Firefox", domain=_FLAG)
    #: `prefers-reduced-motion`: Windows' "Show animations in Windows" off. Off on an ordinary desktop.
    reduced_motion: bool = constant(REDUCED_MOTION, source="an ordinary Windows desktop", domain=_FLAG)
    #: `prefers-reduced-transparency`: Windows' "Transparency effects" off. Off on an ordinary desktop.
    reduced_transparency: bool = constant(REDUCED_TRANSPARENCY, source="an ordinary Windows desktop", domain=_FLAG)
    #: `inverted-colors`: the display's colours inverted by an accessibility setting. Off on an ordinary desktop.
    inverted_colors: bool = constant(INVERTED_COLORS, source="an ordinary Windows desktop", domain=_FLAG)
    #: The Windows high-contrast theme (`ui.useAccessibilityTheme`): it governs `forced-colors` and `prefers-contrast`. Off on an ordinary desktop.
    accessibility_theme: bool = constant(ACCESSIBILITY_THEME, source="an ordinary Windows desktop", domain=_FLAG)
    @property
    def accessibility_overrides(self) -> bool:
        """The one flag the dict of `Profile.to_prefs_dict` has always carried: whether any of the four accessibility facts is on. Read
        only; it is no field, so it is no pin: each of the four is pinned by its own key."""
        return bool(self.reduced_motion or self.reduced_transparency or self.inverted_colors or self.accessibility_theme)


#: retail 159.0, resume() to running of a launch's first AudioContext, the machine warm.
_FIRST_STREAM = "oss-invisible/RetailCaptures bdc09d5, notes/audio-output-latency.md"


@dataclass(frozen=True, kw_only=True)
class AudioProfile:
    """The audio output a page reads: one rate and one channel count for every persona, until a share of Windows
    outputs is measured (#419), and the latency drawn from the retail readings."""
    #: AudioContext.sampleRate, in Hz.
    sample_rate: int = constant(48000, source="#419: one output for every Windows persona, 48 kHz",
                                domain=one_of(44100, 48000, 88200, 96000, 176400, 192000, source='our limit on the pin: the standard rates from 44100 up; a Windows output can run at others, which a pin cannot name'))
    #: The output latency a page reads, in ms.
    output_latency_ms: int = drawn("audio_output_latency",
                                   domain=between(0, 1000, source='our limit on the pin: above a second, sound and picture of a page are visibly apart'))
    #: The two ends of the time the first stream of a process takes to start, in ms; the engine draws one time
    #: between them for each process.
    start_delay_min_ms: int = constant(137, source=_FIRST_STREAM, domain=between(0, 10000, source='our limit on the pin: the first stream starts within ten seconds'))
    start_delay_max_ms: int = constant(552, source=_FIRST_STREAM, domain=between(0, 10000, source='our limit on the pin: the first stream starts within ten seconds'))
    #: The channels of the output.
    max_channel_count: int = constant(2, source="#419: one output for every Windows persona, stereo",
                                      domain=between(1, 32, source='our limit on the pin: 32 channels, the most Web Audio asks an implementation to support'))


@dataclass(frozen=True, kw_only=True)
class CodecProfile:
    """The codecs a page reads with canPlayType, MediaRecorder and MediaSource: on, as Firefox ships them."""
    av1_enabled: bool = constant(True, source="media.av1.enabled, " + _FIREFOX_159,
                               domain=_FLAG)
    webm_encoder_enabled: bool = constant(True, source="media.encoder.webm.enabled, " + _FIREFOX_159,
                               domain=_FLAG)
    #: WebM and MP4, in MediaSource too: the prefs are media.webm.enabled and media.mp4.enabled.
    mediasource_webm: bool = constant(True, source="media.webm.enabled, " + _FIREFOX_159,
                               domain=_FLAG)
    mediasource_mp4: bool = constant(True, source="media.mp4.enabled, " + _FIREFOX_159,
                               domain=_FLAG)


@dataclass(frozen=True, kw_only=True)
class WebGLProfile:
    #: The MSAA sample count, the constant prefs/gpu.py declares webgl.msaa-samples with; no pref reads this field.
    msaa_samples: int = constant(MSAA_SAMPLES, source="constants.MSAA_SAMPLES", pref=False,
                                 domain=one_of(0, 2, 4, 8, 16, source='webgl.msaa-samples, 0 is off; our limit on the pin: Direct3D 11 counts go to 32, and above 16 is refused'))
    #: zoom.stealth.fpp.hw_seed, the seed of the WebGL shader noise: any positive int32, from the seed's own stream, so
    #: no two seeds are known to share it. A pin may name another, never 0.
    render_noise_seed: int = derived(_render_noise_seed_of, parents=("seed",), check=_render_noise_seed,
                                     source="the seed's own stream: draw(seed, 'webgl.render_noise_seed') over the positive int32",
                                     domain=between(1, 2**31 - 1, source='a positive int32: zoom.stealth.fpp.hw_seed, and 0 is no seed'))


@dataclass(frozen=True, kw_only=True)
class FontProfile:
    """The Windows system-font surface a page can read.

    Every Windows machine answers `font: menu` with Segoe UI at 12px, so these are constants: declared here to be
    pinnable and inspectable like every other surface. `ui_size` is a str: nsXPLookAndFeel reads it with
    Preferences::GetFloat, which parses the text of a float pref, and an int pref there is ignored.
    """
    ui_family: str = constant(FONT_UI_FAMILY, source=_SYSTEM_FONTS_SOURCE, domain=matching(_NAME, source="one field of a `|`-separated record"))
    ui_size: str = constant(FONT_UI_SIZE, source=_SYSTEM_FONTS_SOURCE, domain=matching(r"\d+(?:\.\d+)?", source="a number as Preferences::GetFloat parses it"))
    #: The family of -moz-button, -moz-field and -moz-list: Windows Firefox draws them in "MS Shell Dlg 2"
    #: (nsLookAndFeel.cpp, GetLookAndFeelFont), which the bundle resolves to Tahoma.
    dialog_family: str = constant(FONT_DIALOG_FAMILY, source=_SYSTEM_FONTS_SOURCE, domain=matching(_NAME, source="one field of a `|`-separated record"))
    monospace_size: int = constant(FONT_MONOSPACE_SIZE, source=_SYSTEM_FONTS_SOURCE, domain=between(6, 72, source="our limit on the pin: Firefox's monospace default is 13 (font.size.monospace in all.js); outside it, code is unreadable or fills the screen"))
    #: The grayscale coverage levels a Windows glyph edge produces, ascending, for the ClearType gamma and contrast
    #: ([B361]). An empty tuple disables the snap.
    alpha_ladder: Tuple[int, ...] = derived(coverage_ladder, parents=("font.cleartype_gamma", "font.cleartype_contrast"),
                                  source="data/coverage_ladders.json, measured on retail Firefox 151",
                                  domain=between(0, 255, source='8-bit coverage'))
    #: The font manifest the binary parses: families, per-face metrics, aliases and fallback lists.
    manifest: str = constant(FONT_MANIFEST, source="scripts/gen_bundle_font_manifest.py over the bundled fonts",
                             domain=matching(r"# bundle-fonts\.list v3.*", source="the header of the manifest format the binary parses"))
    #: The glyph rasterisation parameters, in the units of their prefs, read once at startup. The ClearType tuning
    #: is a user's choice whose shares are not measured, so every persona is the untuned machine (#419).
    cleartype_gamma: int = constant(FONT_CLEARTYPE_GAMMA, source=_UNTUNED, domain=between(1000, 2200, source='the range of SPI_GETFONTSMOOTHINGCONTRAST, the gamma DirectWrite starts from, in thousandths'))
    cleartype_contrast: int = constant(FONT_CLEARTYPE_CONTRAST, source=_UNTUNED, domain=between(0, 100, source='in hundredths, cut at 1.0 where the glyphs are drawn (ScaledFontDWrite.cpp:446)'))
    cleartype_level: int = constant(FONT_CLEARTYPE_LEVEL, source=_UNTUNED, domain=between(0, 100, source="DirectWrite's ClearType level, 0 to 1, in hundredths"))
    #: DWRITE_PIXEL_GEOMETRY: flat, RGB, BGR.
    cleartype_pixel_structure: int = constant(FONT_CLEARTYPE_PIXEL_STRUCTURE, source=_UNTUNED, domain=one_of(0, 1, 2, source='DWRITE_PIXEL_GEOMETRY: flat, RGB, BGR'))
    #: DWRITE_RENDERING_MODE, without NATURAL_SYMMETRIC (5): measured against retail it does not match (page-05).
    cleartype_rendering_mode: int = constant(FONT_CLEARTYPE_RENDERING_MODE, source=_UNTUNED,
                                             check=_rendering_mode, domain=between(0, 6, source='the values of DWRITE_RENDERING_MODE'))
    freetype_gamma: int = constant(FONT_FREETYPE_GAMMA, source="the FreeType curve that matches DirectWrite's",
                                   domain=between(50, 400, source='in hundredths, cut at 400 where Skia is set up (DrawTargetSkia.cpp:1929)'))
    freetype_contrast: int = constant(FONT_FREETYPE_CONTRAST, source="the FreeType curve that matches DirectWrite's",
                                      domain=between(0, 100, source='in hundredths, cut at 100 where Skia is set up (DrawTargetSkia.cpp:1932)'))
    #: The text quality the engine would otherwise ask the host for: 0 none, 4 standard antialiasing, 5 ClearType
    #: ([B362]).
    system_text_quality: int = constant(FONT_SYSTEM_TEXT_QUALITY, source="an untuned Windows desktop",
                                        check=_text_quality, domain=one_of(*SYSTEM_TEXT_QUALITIES, source='the values the engine accepts (SYSTEM_TEXT_QUALITIES)'))


@dataclass(frozen=True, kw_only=True)
class DesktopProfile:
    """The Windows desktop settings a page reads, declared instead of asked.

    Each is a value whose engine default asks the host, or differs between our Windows and our Linux build. The
    values are retail's, and these are their only copy.
    """
    #: `ui.textScaleFactor`, in percent: Windows' "Text size" slider. It
    #: MULTIPLIES the devicePixelRatio (SystemZoomSettings), so 100 is the
    #: only value that leaves `screen.dpr` the one number for the DPR; a pin
    #: of 125 is a user with bigger text, on top of whatever dpr says.
    text_scale: int = constant(100, source=_RETAIL_DESKTOP, domain=between(100, 225, source='the range of Windows\' "Text size" slider'))
    #: Windows 11's "Automatically hide scroll bars", on by default: scrollbars
    #: draw over the content and a scrolling box loses no width to them,
    #: `offsetWidth - clientWidth` is 0. Off, they take `scrollbar_size`.
    overlay_scrollbars: bool = constant(True, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: The scrollbar drawing (widget.non-native-theme.scrollbar.style,
    #: Theme.cpp): 5 Windows 11, 4 Windows 10, 2 GTK, 0 "the platform's",
    #: which on our Linux build was GTK's fixed 12px. Windows 11 because the
    #: window frame is retail's on Windows 11 (constants.WINDOW_FRAME_BY_DPR).
    scrollbar_style: int = constant(5, source=_RETAIL_DESKTOP, domain=one_of(4, 5, source='the Windows 10 and Windows 11 scrollbar drawings of Theme.cpp'))
    #: SM_CXVSCROLL at 96 dpi, the width a non-overlay scrollbar takes: a
    #: registry setting the engine would otherwise read live.
    scrollbar_size: int = constant(17, source=_RETAIL_DESKTOP, domain=between(10, 64, source='SM_CXVSCROLL (nsLookAndFeel.cpp); our limit on the pin: outside it the bar cannot be grabbed, or covers the content'))
    #: How far a real pointer moves before `dragstart`, both axes: Windows
    #: SM_CXDRAG - 1, 3 at the default; GTK's gtk-dnd-drag-threshold, 8.
    #: Measured with the pointer: retail-like 4px to start, Linux 9 before.
    drag_threshold: int = constant(3, source=_RETAIL_DESKTOP, domain=between(1, 32, source='SM_CXDRAG - 1 (nsLookAndFeel.cpp); our limit on the pin: beyond 32 pixels a drag does not start when a user expects it'))
    #: A click in a scrollbar's track jumps there instead of paging. Off on
    #: Windows; GTK reads the live gtk-primary-button-warps-slider.
    scroll_to_click: bool = constant(False, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: browser.display.document_color_use: 0 on Windows ("only with the OS
    #: high-contrast theme"), 1 on Linux ("never"); with
    #: `hardware.accessibility_theme` on, Windows forces its colours onto
    #: the page and `forced-colors: active` matches.
    document_colors: int = constant(0, source=_RETAIL_DESKTOP, domain=one_of(0, 1, 2, source='the values of browser.display.document_color_use (StaticPrefList.yaml)'))
    #: A page may style a <select>'s popup (dom.forms.select.customstyling):
    #: true on Windows, false on GTK.
    select_styling: bool = constant(True, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: A double click selects the word AND the space after it
    #: (layout.word_select.eat_space_to_next_word): Windows, not Linux. A page
    #: reads it with getSelection() after a real double click.
    word_select_eats_space: bool = constant(True, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: The OS client-certificate module (security.osclientcerts.autoload):
    #: with it the machine's personal certificates answer a server that asks
    #: for one. Off: the persona has none.
    os_client_certs: bool = constant(False, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: The content-exposed AccentColor follows the theme's accent
    #: (widget.non-native-theme.use-theme-accent): false on Windows, where it
    #: is Firefox's blue stand-in; true on Linux, the GTK theme's.
    theme_accent: bool = constant(False, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: ui.hourCycle, 0 = the locale decides, which is what Windows does. On
    #: Linux this IntID read GNOME's clock-format live, so a host set to 24h
    #: changed every `toLocaleTimeString()`.
    hour_cycle: int = constant(0, source=_RETAIL_DESKTOP, domain=between(0, 24, source='ui.hourCycle: 0 the locale; our limit on the pin, only the GTK build reads it, as 12 or 24 (OSPreferences_gtk.cpp)'))
    #: Tabbing into a pre-filled field selects all of it
    #: (ui.selectTextfieldsOnKeyFocus): hardcoded on Windows, the live
    #: gtk-entry-select-on-focus on Linux.
    select_on_focus: bool = constant(True, source=_RETAIL_DESKTOP, domain=_FLAG)
    #: The system colours, light and dark, as `ui.<name>|<light>|<dark>`
    #: records, one per line, the dark part empty where the scheme does not
    #: move it. See `_fpforge.palette` for how each was measured. Its domain is a text: the shape of each record is
    #: read, and refused with the line, by `prefs.desktop._palette_prefs`.
    palette: str = constant(PALETTE, source=_RETAIL_DESKTOP, domain=matching(r".+", source="a text; each record is read and refused by prefs.desktop._palette_prefs"))

#: `Profile.to_prefs_dict()`: the key the sampler of the 76 gave it -> the field of the profile it is now. Written once,
#: here. A dotted path is read off the profile; the desktop group is `desktop_<name>` -> `desktop.<name>` for each of its
#: fields. The seven keys of `_PREFS_DICT_CONSTANTS` were locked values of that sampler and are not fields of the profile:
#: they are read from the one constant that owns them.
_PREFS_DICT_FIELDS = {
    "stealth_seed": "seed",
    "webgl_vendor": "gpu.vendor",
    "webgl_renderer": "gpu.renderer",
    "gfx_device": "gpu.device",
    "screen_w": "screen.width",
    "screen_h": "screen.height",
    "screen_avail_w": "screen.avail_width",
    "screen_avail_h": "screen.avail_device_height",
    "dpr": "screen.dpr",
    "screen_tier": "screen.tier",
    "screen_refresh_hz": "screen.refresh_hz",
    "screen_color_depth": "screen.color_depth",
    "taskbar_px": "screen.taskbar_px",
    "hw_concurrency": "hardware.concurrency",
    "storage_quota_mb": "hardware.storage_quota_mb",
    "max_touch_points": "hardware.max_touch_points",
    "voices": "hardware.voices",
    "fake_media_devices": "hardware.fake_media_devices",
    "media_enumeration_ms": "hardware.media_enumeration_ms",
    "storage_enabled": "hardware.storage_enabled",
    "accessibility_overrides": "hardware.accessibility_overrides",
    "audio_sample_rate": "audio.sample_rate",
    "audio_output_latency_ms": "audio.output_latency_ms",
    "audio_start_delay_min_ms": "audio.start_delay_min_ms",
    "audio_start_delay_max_ms": "audio.start_delay_max_ms",
    "audio_max_channel_count": "audio.max_channel_count",
    "av1_enabled": "codec.av1_enabled",
    "webm_encoder_enabled": "codec.webm_encoder_enabled",
    "mediasource_webm": "codec.mediasource_webm",
    "mediasource_mp4": "codec.mediasource_mp4",
    "msaa_samples": "webgl.msaa_samples",
    "font_ui_family": "font.ui_family",
    "font_ui_size": "font.ui_size",
    "font_dialog_family": "font.dialog_family",
    "font_monospace_size": "font.monospace_size",
    "font_alpha_ladder": "font.alpha_ladder",
    "font_manifest": "font.manifest",
    "font_cleartype_gamma": "font.cleartype_gamma",
    "font_cleartype_contrast": "font.cleartype_contrast",
    "font_cleartype_level": "font.cleartype_level",
    "font_cleartype_pixel_structure": "font.cleartype_pixel_structure",
    "font_cleartype_rendering_mode": "font.cleartype_rendering_mode",
    "font_freetype_gamma": "font.freetype_gamma",
    "font_freetype_contrast": "font.freetype_contrast",
    "font_system_text_quality": "font.system_text_quality",
    "dark_theme": "dark_theme",
    "branding": "branding",
    "browsing_history": "browsing_history",
    **{"desktop_" + f.name: "desktop." + f.name for f in fields(DesktopProfile)},
}
_PREFS_DICT_CONSTANTS = {
    "user_agent": "USER_AGENT",
    "platform": "PLATFORM_OVERRIDE",
    "oscpu": "OSCPU_OVERRIDE",
    "app_version": "APPVERSION_OVERRIDE",
    "app_code_name": "APP_CODE_NAME",
    "product_sub": "PRODUCT_SUB",
    "webdriver": "WEBDRIVER",
}


@dataclass(frozen=True, kw_only=True)
class Profile:
    """The machine a seed describes: `generate_profile(seed)`, with pins `generate_profile(seed, pin={...})`."""
    seed: int = the_seed()
    gpu: GPUProfile
    screen: ScreenProfile
    hardware: HardwareProfile
    audio: AudioProfile
    codec: CodecProfile
    webgl: WebGLProfile
    font: FontProfile
    desktop: DesktopProfile
    #: prefers-color-scheme: light, the Windows default. The dark theme on desktop is not measured (#419).
    dark_theme: bool = constant(False, source="the Windows default", domain=_FLAG)
    #: The branding a page reads: one of BRANDING_SETS, or the absolute path of a zip archive holding exactly
    #: BRANDING_FILES at its root.
    branding: str = constant(BRANDING, source="the retail brand", check=_branding, domain=matching(r"[^\n]+", source="one line: a set of BRANDING_SETS or the path of an archive"))
    #: The sites the persona has visited, {name, category, cookie_profile}, which the cookie pre-seed reads. No pref
    #: reads them.
    browsing_history: List[Dict[str, str]] = drawn("browsing_history", pref=False)
    #: The Windows version the engine declares, `10.0.<build>.<ubr>`: what a page reads of the system through
    #: STEALTHFOX_WINDOWS_VERSION and MOZ_GFX_SPOOF_WINDOWS_VERSION. No pref reads it.
    windows_version: str = drawn("windows_versions", pref=False)

    def to_prefs_dict(self) -> Dict[str, Any]:
        """The flat dict of the sampler of the 76, kept for the consumers of the core that read it.

        The keys are the sampler's (`screen_w`, `webgl_renderer`, `hw_concurrency`, ...) and every value is the field
        of this profile it stands for, so a pin shows here as it does on the profile. `screen_avail_h` is the work
        area's height that the engine is given: the screen's height less the taskbar at the scale. The values are those of the
        generator of the 77, which moved once for #419: a seed gives the machine this profile describes, not the one
        the 76 gave it. It has 69 of the 71 keys of the sampler. `intra_tier`, the label of the budget, standard or
        premium draw of the old sampler, is absent: the new generator has no such draw, and none is made up.
        `gpu_class`, the class of the GPU the 76 drew the screen and the browsing history for, is absent too: the
        screen and the history no longer depend on the GPU. `user_agent`, `platform`, `oscpu`, `app_version`,
        `app_code_name`, `product_sub` and `webdriver` are the shared constants of the core (`constants.py`, each with its source in Firefox), which are
        not fields of the profile. This method is going away: its
        removal will be announced before it happens.
        """
        out: Dict[str, Any] = {}
        for key, path in _PREFS_DICT_FIELDS.items():
            value: Any = self
            for part_name in path.split("."):
                value = getattr(value, part_name)
            out[key] = list(value) if key == "browsing_history" else value
        for key, name in _PREFS_DICT_CONSTANTS.items():
            out[key] = getattr(constants, name)
        return out
