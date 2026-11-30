# page-11: voices, codecs, branding and audio come from the profile

**Rule.** The speech voice list, the codecs, the branding and the audio values are declared by the profile.
- The voice list is built from the profile (`zoom.stealth.voices.list`): the voices of the session language, unless a pin names its own. It is never empty and it is not part of the common baseline.
- The codec prefs `media.av1.enabled`, `media.encoder.webm.enabled`, `media.webm.enabled` and `media.mp4.enabled` come from the codec profile. The declared media tables are retail Windows' on every persona.
- The branding comes from an archive named by a `file:` URL in `zoom.stealth.branding.archive`. A branding that names no shipped set, or an archive that is missing, is not a zip or holds other files, is refused when the profile is made.
- Sample rate, output latency and channel count come from the declared prefs (`zoom.stealth.audio.*`).
- `zoom.stealth.audio.fp_noise` is `False` by default, so the `OfflineAudioContext` noise is off.

**Enforced by.** `tests/test_voices_by_language.py::test_a_session_declares_the_voices_of_its_language` and `::test_the_list_is_never_empty` fail when the voice list does not follow the language or is empty. `tests/test_voices_as_windows_lists_them.py::test_the_voices_come_in_the_order_windows_lists_them` fails when the voices are not in the Windows order. `tests/test_codec_tables_are_retail_on_every_persona.py::test_every_persona_keeps_retail_windows_answers` fails when a persona's codec answers differ from retail Windows. `tests/test_branding.py::test_every_shipped_set_can_be_pinned_and_is_declared_as_its_archive`, `::test_a_value_that_names_no_branding_is_refused_at_birth` and `::test_a_missing_archive_is_refused_at_birth` fail when the branding is not declared as an archive or a bad one is accepted. `firefox_antidetect_patch: fingerprint/audio/noise/src/dom/media/gtest/TestStealthAudioNoise.cpp` fails when the audio noise acts while the switch is off.

**Why.** The voice list of `speechSynthesis` changes with the language, so a fixed English list is wrong in every other locale. Codecs are a surface a page reads. On Windows, audio noise would be a sign of tampering for a studied detection system. Without the noise the audio value is independent of the host and equal to that of a real Firefox.

**Files.** `src/invisible_core/prefs.py` (`_apply_voices`, `_apply_codecs`, `_apply_branding`, `_apply_audio`), `src/invisible_core/_fpforge/profile.py` (`voices_for`, `branding_archive`), `firefox_antidetect_patch: fingerprint/audio/noise/FEATURE.md`, `firefox_antidetect_patch: fingerprint/audio/context-values/FEATURE.md`, `firefox_antidetect_patch: fingerprint/media/speech-voices/FEATURE.md`, `firefox_antidetect_patch: fingerprint/media/decode-declaration/FEATURE.md`, `firefox_antidetect_patch: fingerprint/js-surface/branding/FEATURE.md`.

**Don't.**
- Use the engine's defaults for the codecs, or keep the voice list in the baseline.
- Turn the audio noise on by default.
