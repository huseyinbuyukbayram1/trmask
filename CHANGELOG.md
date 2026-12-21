# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-12-21

### Added

- `Masker.mask_json()`: masks strings and integers inside parsed JSON, keeping keys and
  structure. The field name acts as a cue word (`{"phone": "5321234567"}` is detected), and
  an optional `counts` mapping collects per-type statistics.
- `secret_keys` option: fields whose value is always masked completely (reported as `SECRET`,
  or a type you choose), also in `partial` mode. Names match ignoring case and `_ - .`.
- CLI: `--json` (JSON Lines; non-JSON lines fall back to text masking) and `--secret-key NAME`.

## [0.2.0] - 2026-12-21

### Added

- Opt-in `NAME` and `ADDRESS` detectors (`entities=["NAME", "ADDRESS"]`, CLI `--entities`).
  `trmask.OPTIONAL_ENTITY_TYPES` lists them; `trmask.ENTITY_TYPES` still lists only the nine
  default types, so existing calls behave exactly as before.
- Address detection from neighbourhood / street markers (`Mah.`, `Sok.`, `Cad.`, `Blv.`, ...),
  door number, flat and `İlçe/İl`; a lone street name is not reported.
- Name detection from a short list of unambiguous Turkish given names plus cue words
  (`Müşteri:`, `Ad Soyad:`, `Sayın`, ...).
- Tokenisation treats names and addresses as equal regardless of case and spacing.

### Notes

- Enabling `NAME` / `ADDRESS` lowers throughput (measured: about 100k -> 56k lines/s with `NAME`,
  69k with `ADDRESS`, 45k with both); the default set is unaffected.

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
