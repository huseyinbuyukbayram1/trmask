# Interview Q&A for trmask

Fifteen questions you may get about this project, with short, honest answers. Numbers come
from the benchmark in the README (Apple M4, Python 3.14, single thread).

---

**1. What problem does trmask solve, and why isn't a regex enough?**
Logs and LLM prompts leak personal data (KVKK context). A regex like `\d{11}` matches every
11-digit number (order ids, counters, timestamps). Turkish identifiers carry check digits, so
the regex only *proposes* a candidate and a checksum *decides*. A random 11-digit number passes
the TCKN check about 1 time in 100, so the noise drops by two orders of magnitude.

**2. Explain the TCKN algorithm.**
Eleven digits, first one not 0. The 10th digit is `(7 x (sum of digits 1,3,5,7,9) - (sum of
digits 2,4,6,8)) mod 10`. The 11th is the sum of the first ten digits mod 10. Example:
`123456789` gives odd sum 25, even sum 20, so `d10 = (175 - 20) mod 10 = 5` and
`d11 = (45 + 5) mod 10 = 0`, i.e. `12345678950`. Some sources say "7 x odd + 9 x even": the
same thing, because 9 and -1 are equal mod 10.

**3. How does the VKN check differ, and why is it weaker?**
It is a weighted sum over the first nine digits (`tmp = (digit + 9 - i) mod 10`, then
`tmp x 2^(9-i) mod 9`, with a special case mapping 0 to 9) and the 10th digit is
`(10 - sum mod 10) mod 10`. It is weaker simply because it has one check digit: a random
10-digit number passes 1 time in 10, versus 1 in 100 for a TCKN. That is why a bare VKN gets
lower confidence. Honest caveat: I implemented it from two secondary sources (and reproduced a
published worked example); I could not find a primary document from the tax authority.

**4. How do you validate a Turkish IBAN?**
Check the shape (`TR` + 24 digits, 26 chars, spaces allowed), move the first four characters
to the end, replace letters by numbers (A=10 ... Z=35), and require that the big integer mod 97
equals 1 (ISO 7064 MOD 97-10). Python has arbitrary-precision ints so there is no need for the
usual "process 9 digits at a time" trick, though the docs show that by hand. Mod 97 catches every
single-digit error, which the tests verify exhaustively.

**5. Why one combined regex, and what is the trap with alternation?**
One compiled alternation scanned in C is much faster than nine passes in Python. The trap:
alternation commits to the first branch that *matches*, even if that branch's checksum then
fails, hiding a valid candidate of another type at the same position (a failed VKN would hide a
phone number). So the combined regex is only a **locator**; at each hit every detector
re-matches at that offset, validates, and the best `(confidence, length, order)` wins.

**6. How fast is it, and what did you do about it?**
About 94-98 thousand lines per second (8.4-8.7 MB/s) on 1,000,000 synthetic log lines with
10% PII, and the file read alone is ~16 million lines/s, so the scanning dominates. The first
version managed ~45 thousand. Profiling showed two causes: every alternative was tried at
every character, and the plate pattern fired on the `01T12` inside every ISO timestamp. Fixes:
patterns start with a cheap character test before any look-behind, a `-` look-behind for
plates, and per-line gating (no `@` in the line means the e-mail alternative is not even
compiled in for that line). It is pure Python regex, so a native implementation would be
faster; I did not claim otherwise.

**7. What about catastrophic backtracking (ReDoS)?**
Patterns avoid nested unbounded quantifiers. The e-mail look-behind means a match can only start
at the beginning of a word, so a long word is scanned once, not once per character. Digit
patterns have fixed lengths. There is a Hypothesis test that feeds arbitrary text and
PII-shaped noise to `detect`, but I did not do formal ReDoS analysis, only construction rules
plus testing.

**8. How does the confidence score work? Is it a probability?**
No, it is a ranking heuristic, not a calibrated probability. Each validator returns a base
value from how convincing the checksum is (IBAN 0.95, TCKN 0.85, VKN 0.55, ...). A nearby cue
word ("TC", "IBAN", "tel") adds 0.3. The default threshold of 0.5 gives the required behaviour:
a valid TCKN is found without context, a bare 10-digit number is not called a phone number
without a cue. The constants are my judgement and are documented; they are not tuned on real data.

**9. What false positives remain?**
Random 11-digit counters pass the TCKN checksum 1% of the time: in the benchmark 1,331 of
899,500 clean lines (0.148%) were flagged, all of that kind. Version strings look like IPv4.
A decision I made from the benchmark: Unix timestamps (10 digits, mid-2014 to 2033) pass the
VKN check one in ten times, so such numbers are only reported with a cue word. The cost is that
a real VKN starting with 14-19 also needs one.

**10. How does tokenize mode work, and what are the privacy implications?**
The first distinct TCKN becomes `<TCKN_1>`, the next `<TCKN_2>`; the same value always maps to the
same token within a vault, after normalising spelling (IBAN with or without spaces, `+90` vs
`0` phone numbers, e-mail case). The mapping is only in memory unless the user passes a file
path. That file holds real personal data, so it is created with mode 0600 from the first byte
(`os.open` with a mode, not write-then-chmod). Tokens are counters, not hashes, so a token
reveals nothing about the value; but anyone who gets the map can reverse everything.

**11. What are LLMGuard's limits, and why does it not depend on an LLM SDK?**
It wraps any `fn(prompt) -> str`, so it works with every SDK and is trivial to test. Limits: if
the model rewrites a token (drops the brackets) it cannot be restored; the model still sees
everything that was *not* detected (names, addresses); and a literal `<TCKN_1>` in user text
would be confused with a token. Streaming is handled by holding back text from the last `<`
until a token is complete.

**12. How did you test it without real data?**
Everything is synthetic. `tests/generators.py` builds valid numbers by *computing* check digits,
using different (equivalent) formulas than the validators, plus independent oracle functions.
Required false-positive tests cover invalid 11-digit numbers, order ids and timestamps.
Hypothesis checks that every generated valid TCKN/VKN/IBAN/card is found and that changing one
digit makes it disappear. The tests found real bugs: `partial(keep=0)` masked nothing because
`xs[0:-0]` is empty, and `a::b` was accepted as IPv6. The benchmark (which plants decoys on
purpose) found the other two: plates matching inside ISO timestamps and Unix timestamps being
reported as VKNs.

**13. Why not use ML / NER?**
For these formats rules are better: they are exact, explainable, deterministic and fast, and
need no model download (zero dependencies was a goal). ML helps most for names and addresses. Since 0.2.0 trmask has opt-in
rule-based `NAME` and `ADDRESS` heuristics (given-name list, cue words, address markers); they
are weaker than a trained NER model and say so. A `denylist` handles known strings; an NER
backend could be an optional extra later.

**14. Is masking enough for KVKK compliance?**
No, and the README says so. Masking is one technical measure. Whether `partial` output (which
still shows four characters) or tokenised data counts as anonymised depends on the context, and
tokenisation is pseudonymisation, since the map can reverse it. This is a tool, not legal advice.

**15. What would you improve next, and what are you unsure about?**
Next: a native or `regex`-module backend for speed, better name coverage (surnames), calibrating
the confidence constants on real (consented) data. Unsure about: the VKN algorithm's primary source; the phone
patterns only check shape, not operator allocation; plate digit counts (I allow 2-4 and rely on
low confidence); IBAN account parts with letters are not recognised; and the confidence
constants are heuristics.

**16. Why does `mask_json` pass the key to the detectors instead of just masking the dumped text?**
Three reasons. Escapes: in `json.dumps` output `"Ay\u015fe"` no longer looks like a name.
Evidence: `{"phone": "5321234567"}` is clearly a phone number, but a bare 10-digit run alone is
not, so I show the scanner `"phone: <value>"` and reuse the cue-word mechanism instead of building
a second one. Secrets: a password has no format, so `secret_keys` masks by field name and never
leaves characters visible, even in `partial` mode. The cost: the CLI re-serialises JSON, so
spacing in the output can differ from the input.
