# Contributing to trmask

Thanks for your interest! The project is small on purpose; please keep it that way.

## Ground rules

1. **No real personal data. Ever.** No real TCKN/VKN/IBAN/phone/e-mail, no data from real
   companies or banks, in code, tests, issues or pull requests. Generate fixtures with
   `tests/generators.py` (valid checksums, reserved documentation IP ranges, `example.*` domains).
2. **No runtime dependencies.** The core library uses only the standard library. Development
   tools go in the `dev` extra.
3. **Source every algorithm.** A new checksum or format rule needs a link to a reliable
   definition in a code comment, and a worked example in `docs/HOW_IT_WORKS.md`. If you are not
   sure an algorithm is right, say so in the pull request instead of guessing.
4. **False-positive tests are mandatory.** Every new detector needs tests for things that look
   like it but must not match (see `tests/test_false_positives.py`).
5. **Explain the "why"** in comments for anything non-obvious. The code should be explainable
   line by line.

## Setup

```bash
git clone <your fork>
cd trmask
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

## Checks (run all before opening a pull request)

```bash
ruff check . && ruff format --check .   # lint and formatting
mypy                                     # strict type checking
pytest --cov                             # tests, coverage gate 90%
```

CI runs the same on Python 3.10, 3.11 and 3.12. If you touch the scanner or a regex, also run
`python benchmark/run.py --lines 100000` and mention the numbers: performance regressions are
easy to introduce with regexes.

## Adding a detector

1. Add a validator in `src/trmask/_checksums.py` (pure function, with a source link) or a
   format check in `detectors.py`.
2. Add a `Detector(...)` entry to `BUILTIN_DETECTORS` with: a regex that starts with a cheap
   character test (see the performance notes in `detectors.py`), the validator returning a base
   confidence, and cue words.
3. Add a generator in `tests/generators.py`, positive tests, false-positive tests and, where
   there is a checksum, Hypothesis properties (valid is always found; one wrong digit never is).
4. Update the table in `README.md`, `docs/HOW_IT_WORKS.md` and `CHANGELOG.md`.

## Commits and pull requests

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `perf:`,
`docs:`, `test:`, `refactor:`, `chore:`. Keep commits small and meaningful. Describe in the pull
request what you changed and why, and what you are unsure about.

## Reporting security issues

If you find a way to make `trmask` leak data it should have masked, please do not post real data
in a public issue. Describe the pattern with synthetic values.
