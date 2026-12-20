# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-20

First version.

### Added

- Detectors with checksum or format validation: TCKN, VKN, Turkish IBAN (mod 97), credit card
  (Luhn), phone, license plate, e-mail, IPv4, IPv6.
- Single-pass scanner built on one compiled regex, with confidence scores and context cue
  words (Turkish letter folding).
- Masking modes `redact`, `partial` and reversible `tokenize` with an in-memory `TokenVault`
  (optional JSON map at a user-chosen path, mode 0600).
- `detect()`, `mask()`, and the configurable `Masker` (entity filter, `min_confidence`,
  allowlist, denylist, lazy `mask_lines`).
- `LLMGuard` for prompts and answers: sync, async, chat messages and streamed answers; no LLM SDK
  dependency.
- `trmask` command line tool: files or stdin/stdout, byte-exact streaming, `--mode`,
  `--entities`, `--allow`, `--deny`, `--map`, `--unmask`, `--stats`.
- Test suite with synthetic data generators, false-positive tests and Hypothesis property tests;
  CI for Python 3.10-3.12.
- Benchmark script (`benchmark/run.py`) with ground-truth accuracy reporting.
- Documentation: README, `docs/HOW_IT_WORKS.md`, `docs/INTERVIEW_QA.md`, `CONTRIBUTING.md`.

### Notes

- A VKN-valid 10-digit number between 1.4e9 and 2.0e9 (looks like a Unix timestamp) is reported
  only with context, to avoid a very common false alarm in logs.
