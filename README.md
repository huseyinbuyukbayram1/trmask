# trmask

[![CI](https://github.com/huseyinbuyukbayram1/trmask/actions/workflows/ci.yml/badge.svg)](https://github.com/huseyinbuyukbayram1/trmask/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/trmask.svg)](https://pypi.org/project/trmask/)
[![Python](https://img.shields.io/pypi/pyversions/trmask.svg)](https://pypi.org/project/trmask/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Listed in ToolIndex](https://toolindex.org/badges/toolindex.svg)](https://toolindex.org/)

**Turkey-specific PII detection and masking for logs and LLM prompts. Zero dependencies.**

Generic PII tools do not know Turkish identifiers: they either miss a TCKN, VKN or Turkish IBAN,
or they flag *every* 11-digit number (order ids, timestamps, counters). `trmask` finds
candidates with regular expressions and then **validates the checksum**, so a random 11-digit
number is ignored while a genuine TCKN is caught, with or without context.

* **Detects**: TCKN, VKN, Turkish IBAN (mod 97), credit cards (Luhn), Turkish phone numbers,
  license plates (province 01-81), e-mail, IPv4, IPv6.
* **Masks** three ways: `redact`, `partial`, reversible `tokenize`.
* **`LLMGuard`**: mask a prompt, call any LLM, restore the real values in the answer.
* **CLI** that streams files or pipes.
* Python 3.10+, standard library only, fully typed.

> **Not legal advice.** `trmask` is a technical aid. It does not guarantee KVKK/GDPR
> compliance. See [Limitations](#limitations).

## Install

```bash
pip install trmask            # once published on PyPI
pip install -e ".[dev]"       # from a clone, with test tools
```

## Before and after

```text
2024-05-01T12:30:45Z INFO payout ok tckn=12345678950 order=ORD-20240501-000123 ip=203.0.113.9
```

```bash
trmask app.log --mode partial
```

```text
2024-05-01T12:30:45Z INFO payout ok tckn=12*******50 order=ORD-20240501-000123 ip=20*.*.**3.9
```

The TCKN and the IP are masked; the order id and the timestamp are left alone.

## Quick start

```python
import trmask

text = "Müşteri TC: 12345678950, mail ali.veli@example.com, tel 0532 123 45 67"

for span in trmask.detect(text):
    print(span.type, span.confidence, span.text)
# => TCKN 1.0 12345678950
# => EMAIL 1.0 ali.veli@example.com
# => PHONE 1.0 0532 123 45 67

print(trmask.mask(text))  # redact (default)
# => Müşteri TC: [TCKN], mail [EMAIL], tel [PHONE]
```

`detect(text)` returns a list of `Span(start, end, type, confidence, text)`; `start`/`end` are
offsets into `text`. Pass `entities=["TCKN", "IBAN"]` to restrict the types
(`trmask.ENTITY_TYPES` lists the defaults; `trmask.OPTIONAL_ENTITY_TYPES` the opt-in ones).

### Masking modes

| Mode | `12345678950` becomes | Reversible? |
|---|---|---|
| `redact` | `[TCKN]` | no |
| `partial` | `12*******50` | no (first and last two characters stay visible) |
| `tokenize` | `<TCKN_1>` | yes, with the in-memory token vault |

```python
import trmask

text = "TC: 12345678950, IBAN TR03 9999 9012 3456 7890 1234 56"

print(trmask.mask(text, mode="partial"))
# => TC: 12*******50, IBAN TR** **** **** **** **** **** 56

vault = trmask.TokenVault()
masked = trmask.mask(text, mode="tokenize", vault=vault)
print(masked)
# => TC: <TCKN_1>, IBAN <IBAN_1>
print(vault.unmask(masked) == text)
# => True
```

`partial` keeps spaces and punctuation so the shape stays recognisable, and fully stars out
values of four characters or fewer. `tokenize` is deterministic: the same value always gets the
same token within one vault (even if written differently, e.g. `TR03 9999...` vs `tr039999...`).
The token map lives **only in memory** unless you save it to a path you choose.

### `Masker`: configuration, allowlist and denylist

```python
import re
import trmask

masker = trmask.Masker(
    entities=["TCKN", "EMAIL", "PHONE"],  # only these types (default: all)
    mode="redact",
    min_confidence=0.5,  # default
    allowlist=[  # never mask these
        "support@example.com",
        re.compile(r"\+90 212 555 \d\d \d\d"),  # our public switchboard
    ],
    denylist=["Project Falcon", "Ayşe Yılmaz"],  # always mask these (type CUSTOM)
)

print(masker.mask("Ayşe Yılmaz wrote to support@example.com about Project Falcon"))
# => [CUSTOM] wrote to support@example.com about [CUSTOM]
```

Allowlist strings are compared ignoring spaces, dashes and case; regexes must `fullmatch`.
Denylist entries are literals, matched case-insensitively on word boundaries.
`masker.mask_lines(iterable_of_lines)` masks lazily, in constant memory.

### Confidence and context

Every span has a `confidence` between 0 and 1. A valid checksum gives a base value (TCKN 0.85,
IBAN 0.95, ...). A nearby cue word such as `TC`, `kimlik no`, `IBAN`, `tel`, `plaka`, `vergi`
(any casing, Turkish letters handled) adds 0.3. Spans below `min_confidence` (default 0.5) are
dropped.

* a checksum-valid TCKN is found **without** any context;
* a bare 10-digit number is **not** a phone number unless a cue word like `tel` is near;
* a bare, checksum-valid VKN is only just above the threshold (0.55), because a random
  10-digit number passes the VKN check one time in ten. Use `min_confidence=0.6` to require
  context for VKNs.

Details and the full table are in [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md).

### Names and addresses (opt-in)

Names and postal addresses have no checksum, so `trmask` treats them as **heuristics** and keeps
them off by default: upgrading never changes what an existing call masks, and the default speed
is untouched. Ask for them by name:

```python
import trmask

text = "Müşteri: Ayşe Örnek, Örnek Mahallesi Deneme Sokak No:12 Daire 3 Kadıköy/İstanbul"
print(trmask.mask(text, entities=["NAME", "ADDRESS"]))
# => Müşteri: [NAME], [ADDRESS]
print(trmask.mask(text) == text)  # not part of the default set
# => True
```

* `ADDRESS` looks for `<Name> Mah./Mahallesi`, `<Name> Sok./Sokak/Cad./Caddesi/Bulvarı`, then
  `No:`, `Daire`/`D:` and `İlçe/İl`. A neighbourhood + street + door number scores 0.85;
  a famous street name on its own ("Atatürk Caddesi") is deliberately **not** reported.
* `NAME` needs two or three capitalised words. If the first one is a common Turkish given name
  (a short built-in list) it is reported on its own (0.6); otherwise a cue word such as
  `Müşteri:`, `Ad Soyad:` or `Sayın` must be nearby. Given names that are also everyday words
  (Deniz, Can, Umut, ...) are not in the list, so "Deniz Bank" is left alone.
* CLI: `trmask app.log --entities TCKN,IBAN,NAME,ADDRESS`.
* Cost: enabling them slows scanning (measured on the synthetic log: about 56k lines/s with
  `NAME`, 69k with `ADDRESS`, 45k with both, versus about 100k for the default set).

### JSON and structured logs

Most service logs are JSON by now. `Masker.mask_json()` walks parsed JSON and masks every string
(and integer) value, keeping keys and structure:

```python
from trmask import Masker

masker = Masker(secret_keys=["password", "api_key"])
record = {"user": {"phone": "5321234567", "password": "hunter2"}, "tc": 12345678950}
print(masker.mask_json(record))
# => {'user': {'phone': '[PHONE]', 'password': '[SECRET]'}, 'tc': '[TCKN]'}
```

Why this beats masking the serialised text:

* **The key is evidence.** A bare 10-digit run is not convincing on its own, but under a `phone`
  key it is. The key name is shown to the detectors as a cue word.
* **`secret_keys`** masks a field completely whatever it contains (`password`, `token`, ...),
  even in `partial` mode, which would otherwise leave a few characters readable. Names match
  regardless of case and `_ - .`, so `api_key`, `apiKey` and `API-KEY` are one field.
* **Escapes and numbers.** `"Ay\u015fe"` is checked as the name it encodes, and a TCKN written
  as a JSON number is caught too.

On the command line, `--json` treats every line as one JSON document (JSON Lines). A line that
is not valid JSON is masked as plain text, never dropped:

```bash
trmask app.jsonl --json --secret-key password --secret-key token --mode partial
```

Output is re-serialised, so spacing may differ from the input.

## LLMGuard

Keep personal data out of prompts and put it back into the answer. The guard does not know or
import any LLM SDK: it wraps a plain `function(prompt: str, ...) -> str`.

```python
from trmask import LLMGuard


def call_llm(prompt: str) -> str:
    # Replace with your SDK call. Here the "model" just repeats what it was sent.
    print("model sees:", prompt)
    return f"Summary: {prompt}"


guard = LLMGuard()
safe_call = guard.wrap(call_llm)

answer = safe_call("Write a reply to ali.veli@example.com (TC 12345678950)")
# => model sees: Write a reply to <EMAIL_1> (TC <TCKN_1>)
print(answer)
# => Summary: Write a reply to ali.veli@example.com (TC 12345678950)
```

Also available: `guard.mask_prompt(...)`, `guard.unmask(...)`, `guard.mask_messages(chat_messages)`,
`guard.wrap_async(...)`, `guard.unmask_stream(chunks)` (handles tokens split across streamed
chunks) and `guard.clear()`. Pass your own `Masker` to use an allowlist/denylist:
`LLMGuard(Masker(allowlist=[...]))`. The guard always tokenises, because only tokens can be
restored.

## Command line

```bash
trmask app.log                         # redact, print to stdout
trmask app.log --mode partial -o clean.log
kubectl logs pod | trmask --mode partial | less
trmask app.log -e TCKN,IBAN            # only these types
trmask app.log --allow 12345678950 --deny "Project Falcon"
trmask app.log --stats                 # counts per type on stderr

# reversible: keep the map (it contains the REAL values, treat it like a secret)
trmask app.log --mode tokenize --map tokens.json -o masked.log
trmask answer.txt --unmask --map tokens.json
```

It reads standard input when no file (or `-`) is given, streams line by line, and is
byte-exact: invalid UTF-8 and `\r\n` line endings pass through untouched. The map file is
created readable by you only (mode 0600).

## Detectors

| Type | What is checked | Notes |
|---|---|---|
| `TCKN` | 11 digits, first digit not 0, both check digits | strong on its own |
| `VKN` | 10 digits, official weighted check digit | weak on its own (1 in 10 random numbers pass) |
| `IBAN` | `TR` + 24 digits, ISO 7064 mod 97, with or without spaces | |
| `CREDIT_CARD` | 13-19 digits, Luhn, plausible leading digit (incl. Troy `9792`) | spaces and hyphens allowed |
| `PHONE` | `+90` / `0090` / `0` / bare, mobile `5xx` and landline `2xx-4xx` | format only, separators `space . - ( )` |
| `PLATE` | province `01-81`, 1-3 letters, 2-4 digits, upper case | format only; low confidence without a cue |
| `EMAIL` | practical pattern with a few rejects | |
| `IPV4` / `IPV6` | four octets 0-255; IPv6 verified by `ipaddress` | |
| `ADDRESS` *(opt-in)* | neighbourhood / street markers + door number | heuristic, see above |
| `NAME` *(opt-in)* | 2-3 capitalised words, known given name or cue word | heuristic, see above |

## Benchmark

`python benchmark/run.py` generates a **synthetic** 1,000,000-line log (89.3 MB; about 10% of
the lines contain one or two personal data items, the rest are normal log lines salted with
look-alikes such as order numbers, Unix timestamps and 11-digit counters) and streams it
through `trmask` line by line. Measured values, nothing estimated:

| Step | Seconds | Lines/sec | MB/s |
|---|---:|---:|---:|
| read only (baseline) | 0.06 | 16,387,230 | 1464.0 |
| detect | 10.23 | 97,774 | 8.7 |
| mask `redact` | 10.43 | 95,921 | 8.6 |
| mask `partial` | 10.67 | 93,739 | 8.4 |
| mask `tokenize` | 10.69 | 93,529 | 8.4 |

*Apple M4, macOS (Darwin 25.6.0), Python 3.14.4, trmask 0.1.0, single thread. Raw output:
[benchmark/RESULTS.txt](benchmark/RESULTS.txt). Your numbers will differ.*

Accuracy against the planted ground truth (line level, same run): **100,500 / 100,500** lines
with planted personal data were caught (100.00%), and **1,331 of 899,500** clean lines (0.148%)
were flagged. All of those are 11-digit counters that pass the TCKN checksum by chance, which
is inherent: a random 11-digit number passes with probability 1/100. Pure Python regex
scanning is not the fastest possible; the table above is what you can expect, not a limit of
the design.

## How it works

See [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md) for the checksums worked out by hand, the
confidence model, the single-pass scanner and the performance decisions, and
[docs/INTERVIEW_QA.md](docs/INTERVIEW_QA.md) for common questions about the project.

## Limitations

* **Names and addresses are heuristics, and opt-in.** Without a checksum they will miss some
  (lower-case addresses, surnames after an unlisted first name without a cue word, names in
  non-Latin scripts) and flag others (a brand that starts with a given name, such as
  "Ali Express"; use the allowlist). Free-text descriptions and national-ID formats of other
  countries are not detected; use `denylist` for known strings.
* **A valid checksum is not proof of a real person.** About 1 in 100 random 11-digit numbers
  is a "valid TCKN", and 1 in 10 random 10-digit numbers is a "valid VKN". `trmask` reduces
  such false positives with context and a few heuristics, but cannot remove them.
* **Unix timestamps.** 10-digit numbers between 1.4e9 and 2.0e9 (mid-2014 to 2033) are only
  reported as VKN with a cue word; a real VKN in that range also needs one (or
  `min_confidence=0.4`).
* **Format checks, not allocation tables.** Phone numbers and plates are checked for shape, not
  against operator or registry data. IPv4 also matches version strings such as `1.2.3.4`.
  Credit-card prefixes are a coarse rule, not a full BIN table. IBAN account parts with letters
  are not recognised.
* **Plates** have no checksum; without a cue word such as "plaka" their confidence is only just
  above the threshold.
* **Tokens must come back intact.** `LLMGuard` restores `<TCKN_1>`; if a model rewrites or drops
  the brackets, the value cannot be restored. A literal `<TCKN_1>` already in your text would
  be confused with a token.
* **Token maps contain real personal data** once saved to disk. That is why saving is opt-in
  and the file is created with mode 0600.
* **Obfuscated data** (digits spelled out in words, split across lines, homoglyphs) is not found.
* **Not legal advice.** Whether masked data is still personal data under KVKK, and what you must
  do, depends on your context. `partial` output still reveals four characters. Check with
  your data-protection officer.

> **Disclaimer / Sorumluluk reddi.** This project is not legal advice and does not guarantee
> KVKK (or GDPR) compliance. Bu proje hukuki tavsiye değildir ve KVKK uyumunu garanti etmez.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest --cov          # tests + property tests, coverage gate 90%
ruff check . && ruff format --check . && mypy
python benchmark/run.py --lines 100000
```

All test data is synthetic and generated by [tests/generators.py](tests/generators.py). See
[CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE).
