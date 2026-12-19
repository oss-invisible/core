# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed
- `Profile.to_prefs_dict()` no longer has the key `intra_tier`: it was an internal label of the extraction of the old generator, which the new one does not make.

### Changed
- The values of `Profile.to_prefs_dict()` come from the new generator: a seed gives a different machine than before. The method will be removed, with a notice before it is.
