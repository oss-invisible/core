# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed
- `Profile.to_prefs_dict()` no longer has the key `intra_tier`: it was an internal label of the extraction of the old generator, which the new one does not make.

### Changed
- The values of `Profile.to_prefs_dict()` come from the new generator: a seed gives a different machine than before. The method will be removed, with a notice before it is.
- A pin that makes a machine no real Windows machine is is refused with a `ValueError` that names the pin and the invariant (`invisible_core/_invariants.py`, each with its source).
- A seed must be an int in 0..2**31-1 on every road, the profile and the hand: a seed outside the range or of another type (`42.0`, `"42"`, `True`) is refused instead of converted.
