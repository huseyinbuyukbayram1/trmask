# How trmask works

This document explains every moving part in plain language, with small calculations you can
redo by hand. If you can follow this page you can explain the whole project.

> All numbers below are synthetic. Any valid TCKN/VKN/IBAN could coincide with a real one by
> chance (there are only about a billion of each), so none of them is meant to identify anyone.

Contents

1. [The big picture](#1-the-big-picture)
2. [Why checksums](#2-why-checksums)
3. [TCKN, step by step](#3-tckn-step-by-step)
4. [VKN, step by step](#4-vkn-step-by-step)
5. [IBAN (mod 97), step by step](#5-turkish-iban-mod-97-step-by-step)
6. [Credit cards (Luhn), step by step](#6-credit-cards-luhn-step-by-step)
7. [Detectors that are only format checks](#7-detectors-that-are-only-format-checks)
8. [Confidence and context](#8-confidence-and-context)
9. [The single-pass scanner](#9-the-single-pass-scanner)
10. [Masking modes and the token vault](#10-masking-modes-and-the-token-vault)
11. [LLMGuard](#11-llmguard)
12. [Design decisions and trade-offs](#12-design-decisions-and-trade-offs)
13. [Sources](#13-sources)

---

## 1. The big picture

```
 text ──► locator regex ──► candidate at offset N ──► every detector re-matches at N
                                                          │
                                   validator (checksum / format) accepts or rejects
                                                          │
                              base confidence (+ context boost if a cue word is near)
                                                          │
                       best candidate wins ──► Span(start, end, type, confidence)
                                                          │
                                  Masker: redact / partial / tokenize
```

Two kinds of knowledge are combined:

* a **regex** knows what the data *looks like* (11 digits, `TR` + 24 digits, ...);
* a **validator** knows what a *genuine* value must satisfy (check digits).

A regex alone either misses real values (too strict) or flags every long number (too loose).
The validator is what makes "11 digits" into "a plausible TCKN".

## 2. Why checksums

Identifiers carry **check digits**: redundant digits computed from the others, so typing
mistakes are caught. We use that redundancy backwards: a random number only passes by luck.

| Identifier | Digits | Chance a random number passes the check | Consequence |
|---|---|---|---|
| TCKN | 11 (first is 1-9) | about 1 in 100 | strong evidence on its own |
| VKN | 10 | about 1 in 10 | weak evidence on its own, context matters |
| Luhn (cards) | 13-19 | about 1 in 10 | plus length and prefix rules |
| TR IBAN | 26 chars | about 1 in 97 | plus the fixed `TR` + 24 digits shape |

These probabilities are why base confidences differ (section 8) and why the false-positive
benchmark still finds an occasional random 11-digit counter that is a "valid TCKN" by chance:
1 in 100 is small, not zero. No checksum-only tool can do better than that.

## 3. TCKN, step by step

A T.C. Kimlik No has 11 digits `d1 d2 ... d11`. The first digit is never 0. The last two are
check digits.

* `d10 = (7 x (d1 + d3 + d5 + d7 + d9) - (d2 + d4 + d6 + d8)) mod 10`
* `d11 = (d1 + d2 + ... + d10) mod 10`

**Worked example**, first nine digits `1 2 3 4 5 6 7 8 9`:

1. Odd positions (1st, 3rd, 5th, 7th, 9th): `1 + 3 + 5 + 7 + 9 = 25`
2. Even positions (2nd, 4th, 6th, 8th): `2 + 4 + 6 + 8 = 20`
3. `d10 = (7 x 25 - 20) mod 10 = (175 - 20) mod 10 = 155 mod 10 = 5`
4. `d11 = (1+2+3+4+5+6+7+8+9 + 5) mod 10 = 50 mod 10 = 0`

So `12345678950` is structurally valid, while the famous-looking `12345678901` is not (its
10th digit should be 5, not 0).

Two details worth knowing:

* Some sources write the first rule as "7 x odd **+ 9** x even". That is the same thing: modulo
  10, `9` and `-1` are equal. The tests use the `+ 9` form to *generate* numbers and the `- 1`
  form to *validate* them, so a slip in one formula is caught by the other.
* Python's `%` never returns a negative number, so `(175 - 20) % 10` needs no special care. In
  C or Java a negative intermediate result would need fixing.

## 4. VKN, step by step

A Vergi Kimlik No has 10 digits; the 10th is the check digit. For each of the first nine
digits, at position `i = 0 ... 8`:

1. `tmp = (digit + (9 - i)) mod 10`
2. `res = (tmp x 2^(9 - i)) mod 9`
3. special case: if `tmp != 0` and `res == 0`, use `res = 9`
4. add `res` to a running sum

The check digit is `(10 - (sum mod 10)) mod 10`.

**Worked example**, first nine digits `3 1 4 1 5 9 2 6 5`:

| i | digit | 9-i | tmp = (digit + 9-i) mod 10 | 2^(9-i) | tmp x 2^(9-i) | mod 9 | res |
|---|---|---|---|---|---|---|---|
| 0 | 3 | 9 | 2 | 512 | 1024 | 7 | **7** |
| 1 | 1 | 8 | 9 | 256 | 2304 | 0 | **9** (special case) |
| 2 | 4 | 7 | 1 | 128 | 128 | 2 | **2** |
| 3 | 1 | 6 | 7 | 64 | 448 | 7 | **7** |
| 4 | 5 | 5 | 0 | 32 | 0 | 0 | **0** (tmp is 0, no special case) |
| 5 | 9 | 4 | 3 | 16 | 48 | 3 | **3** |
| 6 | 2 | 3 | 5 | 8 | 40 | 4 | **4** |
| 7 | 6 | 2 | 8 | 4 | 32 | 5 | **5** |
| 8 | 5 | 1 | 6 | 2 | 12 | 3 | **3** |

Sum = 7 + 9 + 2 + 7 + 0 + 3 + 4 + 5 + 3 = **40**. Check digit = `(10 - 40 mod 10) mod 10 = 0`,
so `3141592650` is a structurally valid VKN.

**Why the special case?** When `tmp = 9`, then `9 x anything` is a multiple of 9 and `mod 9`
gives 0, the same result as `tmp = 0`. The rule maps it to 9 so those two inputs stay
distinguishable. A consequence: *any single wrong digit is always detected*, which the
property tests rely on.

## 5. Turkish IBAN (mod 97), step by step

A Turkish IBAN has 26 characters: `TR` + 2 check digits + 5-digit bank code + 1 reserved digit
(0) + 16-character account number. It is often printed in groups of four.

**Validation** (ISO 7064 MOD 97-10):

1. Move the first four characters (`TR` and the check digits) to the end.
2. Replace letters by numbers: A = 10, B = 11, ... Z = 35. So `T = 29`, `R = 27`.
3. Read the result as one big integer and divide by 97. A valid IBAN leaves **remainder 1**.

**Worked example** (synthetic: `TR03 9999 9012 3456 7890 1234 56`):

1. Rearranged: `9999901234567890123456` + `TR03`
2. Letters to numbers: `9999901234567890123456` + `2927` + `03` =
   `9999901234567890123456292703`
3. That integer mod 97 = **1**, so the IBAN is valid.

You do not need big-integer support to do this by hand (or in a 32-bit language): process
the digits in chunks, carrying the remainder forward.

| step | number to divide | mod 97 |
|---|---|---|
| 1 | `999990123` | 51 |
| 2 | `51` + next 7 digits `4567890` = `514567890` | 59 |
| 3 | `59` + next 7 digits `1234562` = `591234562` | 65 |
| 4 | `65` + the last digits `92703` = `6592703` | **1** |

Python integers have arbitrary precision, so the code simply does `int(...) % 97`.

**Generating** a valid IBAN (done in `tests/generators.py`, the opposite direction): put
`00` in place of the check digits, compute the remainder `r` as above, and use `98 - r` as
the check digits. Here `r` came out as 95, so the check digits are `98 - 95 = 03`.

Why this catches typos: mod 97 detects every single-digit error and every swap of two
neighbouring digits. The test suite checks all 24 x 9 single-digit substitutions of an IBAN
exhaustively.

## 6. Credit cards (Luhn), step by step

Luhn (ISO/IEC 7812) is a mod-10 check used by card numbers.

1. From the **right**, leave the check digit alone and **double every second digit** starting
   with the one next to it.
2. If a doubled value is above 9, subtract 9 (same as adding its two digits).
3. Add everything up. A valid number's total is a multiple of 10.

**Worked example**, `79927398713` (the example used by Wikipedia):

```
digits (right to left):   3   1   7   8   9   3   7   2   9   9   7
double every second:      -   2   -  16   -   6   -   4   -  18   -
subtract 9 if > 9:        -   2   -   7   -   6   -   4   -   9   -
final values:             3   2   7   7   9   6   7   4   9   9   7   sum = 70
```

70 is a multiple of 10, so the number is valid.

On top of Luhn we require 13-19 digits, not a run of one repeated digit (`0000...` passes
Luhn!), and a plausible leading digit (2-6, or `9792` for the Turkish domestic Troy scheme).
This is intentionally not a full BIN table.

## 7. Detectors that are only format checks

These have no checksum, so they are weaker and get lower confidence unless context helps:

* **Phone**: optional `+90` / `0090` / `0`, then a 3-digit area or operator code starting with
  2-5 (mobile numbers are `5xx`; landlines `2xx`, `3xx`, `4xx`), then `3 + 2 + 2` digits,
  separated by space, dot, dash or parentheses. It checks the *shape*, not whether an operator
  really allocated the code. A bare 10-digit run with no prefix or separators is too common
  (order numbers!) so it needs a cue word such as "tel".
* **Plate**: province code `01`-`81`, 1-3 letters (no `Q W X`, no Turkish letters), 2-4 digits.
  Upper case only.
* **E-mail**: a practical pattern, not full RFC 5322, plus a few rejects (`a..b@x.com`).
* **IPv4**: four octets 0-255 without leading zeros. Version strings such as `1.2.3.4` match;
  that is inherent.
* **IPv6**: regex for the right *shape* (eight groups, or a `::` form), then Python's standard
  `ipaddress` module checks it. We also require four hex digits in total, because `a::b` is
  both a valid IPv6 address and a C++/Rust scoped name.

## 8. Confidence and context

Every detector returns a **base confidence** from its validator, reflecting how convincing
the format and checksum are on their own:

| Type | Base | Why |
|---|---|---|
| IBAN | 0.95 | `TR` + 24 digits + mod 97 is very specific |
| E-mail | 0.95 | the pattern is very specific |
| TCKN | 0.85 | 1-in-100 checksum |
| Credit card | 0.70 | Luhn is 1-in-10, but length and prefix rules help |
| IPv4 | 0.70 | regex is strict, but version strings look the same |
| IPv6 | 0.65 | checked by the standard library |
| Phone | 0.90 with `+90`/`0090`; 0.75 or 0.60 with a leading `0`; 0.60 with separators only; 0.35 bare | format only, no checksum |
| VKN | 0.55 (0.40 if the number looks like a Unix timestamp) | 1-in-10 checksum |
| Plate | 0.55 (0.40 without spaces, 0.30 for unit-like letters such as `KB`) | no checksum |

If a **cue word** is within 30 characters before or 12 after the match ("TC", "kimlik no",
"IBAN", "tel", "plaka", "vergi", ...), the confidence rises by `0.3` (capped at 1.0). Cue words
are matched after folding Turkish letters to ASCII, so `KİMLİK`, `Kimlik` and `kimlik` all work.

Spans below `min_confidence` (default **0.5**) are dropped. That gives the behaviours people
ask for:

* a checksum-valid TCKN is found **without** any context (0.85 >= 0.5);
* a bare 10-digit run needs context to count as a phone (0.35 + 0.3 = 0.65);
* a VKN without context is only just reported (0.55). Use `min_confidence=0.6` to require a cue.

## 8b. Names and addresses (heuristics, opt-in)

There is no checksum for "this is a person's name", so these two detectors work differently:
they weigh *evidence* instead of verifying a rule, and they are **off by default**.

**ADDRESS.** A Turkish postal address is a chain of components, each "1-3 capitalised words +
marker": `Örnek Mahallesi`, `Deneme Sokak`, then `No:12`, `Daire 3`, `Kadıköy/İstanbul`. The
regex describes that chain; the validator counts which components are present:

| Components found | Confidence |
|---|---|
| neighbourhood + street + number | 0.85 |
| number + (neighbourhood or street) | 0.70 |
| neighbourhood + street, no number | 0.60 |
| a single component | 0.35 (needs a cue such as "adres") |

Why a single street scores low: "Atatürk Caddesi" is a public road, not personal data; the
person-specific part is the door number.

**NAME.** Two or three capitalised words match half of all prose, so shape alone is worth only
0.3 (never reported). A first word from a short list of common given names raises it to 0.6.
A cue word ("Müşteri:", "Ad Soyad:", "Sayın") adds the usual 0.3. Names that are also normal
words (Deniz, Can, Umut) are left out of the list on purpose, otherwise "Deniz Bank" would be
masked.

Two details worth knowing for an interview:

* The pattern refuses to *start* on a label word ("Sayın", "Müşteri"). Otherwise the match would
  swallow the label and the label could no longer act as a cue word in front of the match.
* A look-behind forbids starting inside a word. The scanner retries one character after a
  rejected hit, so without it "AHMET YILMAZ" would be re-tried as "HMET YILMAZ".

Cost: both are skipped unless requested; `ADDRESS` is additionally skipped for any text that
contains no neighbourhood/street marker word. Measured on the synthetic log, enabling `NAME`
costs about 44% throughput and `ADDRESS` about 31%, which is exactly why they are opt-in.

## 9. The single-pass scanner

`trmask/detectors.py` holds the machinery.

**Locator.** All detector regexes are joined with `|` into one compiled regex. The scanner
calls `locator.search(text, pos)` in a loop. Python's regex engine scans in C, so the common
case (no candidate in a long stretch of text) never touches Python code.

**Why not read the winner from a named group?** An alternation commits to the *first* branch
that matches, even when that branch's checksum later fails. Consider ten digits that fail the
VKN check but are a valid phone number: the VKN branch would "win" the position and the phone
would be lost. So the locator is only used to find *where* a candidate may start. At that
offset **every** detector tries `regex.match(text, start)`, its validator runs, and the best
result wins by `(confidence, length, detector order)`.

**Resuming.** After a hit is accepted the scan resumes at its end (so spans never overlap).
After a rejected hit it resumes one character later. The look-behinds in the digit patterns
make a match inside a longer digit run impossible, so this cannot be quadratic.

**Performance tricks** (each one was measured, see the benchmark section of the README):

* *First-character-first patterns.* The scanner tries every alternative at every character
  of the text. A pattern that starts with a look-behind pays for an assertion at each letter
  and space; one that starts with `\d` fails instantly. So digit patterns consume the first
  digit and *then* assert about the characters before it: `[1-9](?<!\d\d)...` means "a digit
  not preceded by a digit".
* *Timestamp guard.* An early version let the plate detector match the `01T12` inside every
  ISO timestamp (`2024-05-01T12:30:45`), producing ~1 candidate per log line. A look-behind
  that rejects a preceding `-` removed about 98% of those hits (101,465 to 1,465 on a
  100,000-line sample).
* *Per-line gating.* E-mail needs an `@`; IPv6 needs `::` or seven colons. `"@" in text` is a
  C-speed memory search, so for lines without them those two alternatives are left out of the
  regex entirely (variants are compiled lazily and cached).
* *Shared compiled scanners.* `get_scanner` is cached per entity set.

**No catastrophic backtracking.** Patterns avoid nested unbounded quantifiers; the e-mail
pattern's look-behind prevents re-scanning the same word from every character.

## 10. Masking modes and the token vault

Given the spans, `Masker.mask` builds the output in one pass (`pieces` joined once):

| Mode | Result for `12345678950` | Notes |
|---|---|---|
| `redact` | `[TCKN]` | irreversible |
| `partial` | `12*******50` | first and last two letters/digits stay; separators are kept so shapes remain recognisable (`TR** **** ... 56`); values of 4 or fewer characters are fully starred |
| `tokenize` | `<TCKN_1>` | deterministic and reversible through the vault |

**Token vault.** The first distinct TCKN becomes `<TCKN_1>`, the next `<TCKN_2>`, and the same
value always gets the same token inside one vault, so a model can still tell that two
sentences are about the same person. Values are first reduced to a **canonical key** so
spelling differences do not create new tokens: `TR33 0006...` and `tr330006...` are the same
IBAN; `0532 123 45 67` and `+90 (532) 123 45 67` are the same phone (last ten digits); e-mail
is case-folded.

The map lives only in memory. `vault.save(path)` / `--map FILE` write it to a path **you**
choose, readable only by you (mode 0600), because the file contains the real personal data.

## 11. LLMGuard

```
prompt ──► tokenize ──► your function ──► answer ──► restore tokens ──► caller
         (<TCKN_1>)     (the LLM call)             (<TCKN_1> -> value)
```

`LLMGuard.wrap(fn)` returns a function with the same signature. It never imports an LLM SDK;
`fn` is any callable that takes the prompt string first and returns the answer string. Chat
messages (`mask_messages`), async functions (`wrap_async`) and streamed answers
(`unmask_stream`) are covered. A token can be split across streamed chunks (`"<TC"`,
`"KN_1>"`), so the stream unmasker holds back text from the last `<` until the token is
complete.

Honest limits: if the model rewrites a token (`TCKN_1` without brackets, or translates around
it), it cannot be restored; the guard only restores tokens it issued.

## 11b. JSON and structured logs

`mask_json(data)` walks the parsed structure (dicts, lists, tuples) and masks each string and
integer leaf with the same scanner. Three design points:

1. **Why not `mask(json.dumps(data))`?** In dumped text a value such as `"Ay\u015fe"` is
   escape-encoded and no longer looks like the name it stands for; and the structure is lost
   as soon as a replacement contains a quote. Walking the parsed data avoids both.
2. **The key is a cue.** Detectors look at the 30 characters before a match for cue words.
   For a leaf with key `phone` the scanner is shown `"phone: <value>"`, so the existing cue
   mechanism sees the key; spans are then shifted back onto the value, and any span that starts
   inside the key text is discarded. No new matching machinery was needed.
3. **`secret_keys` bypass detection.** A password has no format to recognise, so the rule is by
   name: the whole value (every leaf below that key) is replaced. In `partial` mode a secret is
   fully redacted, because `partial` would otherwise leave four characters of a password
   readable. Key names are normalised (letters and digits, case-folded) so `api_key`,
   `apiKey` and `API-KEY` are one field.

Integers are scanned as text (`12345678950` -> `[TCKN]`) but stay integers when nothing in them
is masked, so counters and ids are not turned into strings. Floats, booleans and `null` are
never touched. The CLI's `--json` mode parses each line, calls `mask_json`, and re-serialises
with `ensure_ascii=False` (so Turkish letters stay readable); a line that is not valid JSON is
masked as plain text rather than dropped, since one malformed record must not leave the rest of
a file unmasked.

## 12. Design decisions and trade-offs

* **Zero runtime dependencies.** Easier to audit, vendor and install in locked-down
  environments; the standard library has everything needed (`re`, `ipaddress`, `json`).
* **Regex + checksum, no ML.** Fast, explainable, deterministic. The price: names, addresses
  and other free-text PII are out of scope (use the `denylist` for known names).
* **Unix timestamps vs VKN.** A ten-digit epoch time (mid-2014 to 2033) passes the VKN check
  one time in ten, which in a real log is the most common false alarm. Such numbers are only
  reported with a cue word. The cost: a real VKN starting with 14-19 needs a cue as well (or
  `min_confidence=0.4`). This was found by the benchmark, which plants decoys on purpose.
* **Demote, don't reject** where the rule is only a heuristic: `34 KM 123` is a valid plate
  series that also looks like "34 km", so it needs the word "plaka" instead of being
  discarded forever.
* **Streaming, line by line.** PII in these formats never spans a newline, so memory stays
  constant and `trmask` works in pipes (`... | trmask | ...`).
* **Byte-exact I/O.** The CLI reads and writes bytes and decodes with `surrogateescape`, so a
  log containing invalid UTF-8 comes out unchanged except for the masked parts.

## 13. Sources

Checked while writing the code (also cited in `src/trmask/_checksums.py`):

* TCKN: <https://www.tcknvkn.com/nasil-calisir> and
  <https://www.egemeclisi.com/tc-kimlik-numaralarinin-algoritmasi> (agree with each other).
* VKN: <https://www.tcknvkn.com/nasil-calisir> and
  <https://herokit.lyconiq.com/tr/articles/vkn-validation.html>. I could not reach a primary
  document from the tax administration, so the VKN algorithm rests on these secondary
  sources; the worked example published at the first link reproduces exactly with this code.
* IBAN and the Turkish length/structure: <https://en.wikipedia.org/wiki/International_Bank_Account_Number>
* Luhn: <https://en.wikipedia.org/wiki/Luhn_algorithm> (ISO/IEC 7812-1)
* Plate structure (province 01-81 + 1-3 letters + digits):
  <https://tr.wikipedia.org/wiki/T%C3%BCrkiye_ta%C5%9F%C4%B1t_plaka_kodu>
* Phone numbering shape: ITU-T E.164 (<https://en.wikipedia.org/wiki/E.164>)
