"""Detectors and the single-pass scanner.

Design in one paragraph
-----------------------
Every detector is a (regex, validator) pair. The regex only *proposes* a candidate; the
validator (checksum / format check) *accepts or rejects* it and returns a base confidence.
All regexes are joined into ONE compiled alternation (the "locator"). The scanner walks the
text once with ``locator.search``; at every hit it asks each detector to re-match at exactly
that start offset, validates, and keeps the best candidate. Hits are rare compared with text
length, so the expensive work (validation) runs almost never, while the common path is a
single C-level regex scan.

Why not one alternation with named groups? Because regex alternation commits to the *first*
branch that matches, even if its checksum later fails - a failed 10-digit VKN candidate would
hide a valid 10-digit phone number at the same offset. Using the locator only to find
*where* something might be, and letting every detector vote at that offset, avoids that.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

from . import _checksums as ck
from ._names import FIRST_NAMES
from .types import Span

# --------------------------------------------------------------------------------------
# Confidence model
# --------------------------------------------------------------------------------------
# base confidence  = how convincing the format+checksum alone is (random data passes a TCKN
#                    check ~1/100, a VKN or Luhn check ~1/10, hence the different values)
# context boost    = added when a cue word ("TC", "IBAN", "tel", ...) is near the match
DEFAULT_MIN_CONFIDENCE = 0.5
CONTEXT_BOOST = 0.3

_CUE_BEFORE = 30  # characters of text before the match inspected for cue words
_CUE_AFTER = 12  # ... and after it (covers "12345678901 (TC)")

# Turkish letters -> ASCII so cue words can be written once, in ASCII, and still match
# "KİMLİK", "kimlik", "Kimlık", "TELEFON" ... (Python's str.lower() alone turns "İ" into
# "i" + a combining dot, which would silently break matching.)
_FOLD = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosucgiosu")


def _fold(text: str) -> str:
    return text.translate(_FOLD).lower()


def _cue(words: str) -> re.Pattern[str]:
    # No trailing boundary on purpose: Turkish is agglutinative ("kimliği", "telefonu").
    return re.compile(r"(?<![a-z])(?:" + words + ")")


# Digit boundaries. A number must not be glued to other digits, and must not be the integer
# or fractional part of a decimal ("3.14159265358" must not yield an 11-digit candidate).
#
# Performance note ("why are the look-behinds AFTER the first digit?"): the scanner tries
# every detector at every character, so the cheapest possible test must come first. A pattern
# that starts with a look-behind pays for an assertion at every letter and space of the log;
# a pattern that starts with ``\d`` fails immediately on those. So the first digit is consumed
# first and the look-behind then looks at the two (or three) characters ending at it:
#   (?<!\d\d)      <=> the character before this digit is not a digit
#   (?<!\d[.,]\d)  <=> this digit is not the first digit after "<digit>." or "<digit>,"
_AFTER_FIRST_DIGIT = r"(?<!\d\d)(?<!\d[.,]\d)"
_NUM_R = r"(?!\d)(?![.,]\d)"

Validator = Callable[[str], float | None]


@dataclass(frozen=True)
class Detector:
    """A named (regex, validator, cue words) triple."""

    name: str
    pattern: str
    validate: Validator
    cue: re.Pattern[str] | None = None
    regex: re.Pattern[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "regex", re.compile(self.pattern))


# --------------------------------------------------------------------------------------
# Validators: return a base confidence, or None to reject the candidate
# --------------------------------------------------------------------------------------
def _digits(text: str) -> str:
    return "".join(c for c in text if "0" <= c <= "9")


def _v_tckn(text: str) -> float | None:
    return 0.85 if ck.tckn_is_valid(text) else None


def _v_vkn(text: str) -> float | None:
    if not ck.vkn_is_valid(text):
        return None
    # A random 10-digit number passes the VKN check ~10% of the time (a TCKN: ~1%), so a bare
    # VKN is weak evidence: 0.55 only just clears the default 0.5 threshold. Raise
    # min_confidence to 0.6 if you only want VKNs that come with a cue word ("VKN", "vergi").
    #
    # The worst offender in real logs is the Unix timestamp in seconds: every value from
    # mid-2014 to 2033 is a 10-digit number in [1.4e9, 2.0e9) and one in ten of them is a
    # "valid VKN". Below the default threshold they need a cue word; the price is that a real
    # VKN starting with 14-19 also needs one (or min_confidence <= 0.4).
    if 1_400_000_000 <= int(text) < 2_000_000_000:
        return 0.4
    return 0.55


def _v_iban(text: str) -> float | None:
    return 0.95 if ck.tr_iban_is_valid(text) else None


def _v_card(text: str) -> float | None:
    return 0.7 if ck.card_is_plausible(_digits(text)) else None


def _v_phone(text: str) -> float | None:
    seps = sum(c in " .-()" for c in text)
    if text.startswith(("+", "00")):
        return 0.9  # an explicit country code is a strong signal
    if text.startswith("0"):
        # "05xx..." is the everyday way to write a mobile number. A bare 11-digit landline
        # like 02121234567 looks more like any other long number, hence slightly lower.
        return 0.75 if seps or text[1:2] == "5" else 0.6
    # No prefix at all: 10 digits. Only convincing when typed with separators
    # ("532 123 45 67"); a bare 10-digit run is far too common (order numbers, VKNs).
    return 0.6 if seps >= 2 else 0.35


# Letter groups that look like units/abbreviations ("81 KB 1024", "10 MB 100") but are also
# valid plate series ("34 KM 123" exists). They are not rejected, only demoted so they need a
# cue word such as "plaka" to be reported.
_NOT_PLATE_LETTERS = frozenset(
    {"KB", "MB", "GB", "TB", "KG", "CM", "MM", "KM", "ML", "MG", "HZ", "KW", "MW", "PM", "AM"}
)
_PLATE_PARTS = re.compile(r"(\d{2}) ?([A-Z]{1,3}) ?(\d{2,4})")


def _v_plate(text: str) -> float | None:
    m = _PLATE_PARTS.fullmatch(text)
    if m is None:
        return None
    if m.group(2) in _NOT_PLATE_LETTERS:
        return 0.3
    # The regex already limits the province code to 01-81. Without the canonical spaces
    # ("34ABC123") it is much more likely to be some other identifier.
    return 0.55 if " " in text else 0.4


def _v_email(text: str) -> float | None:
    local, _, domain = text.rpartition("@")
    if ".." in text or local.endswith(".") or domain.startswith((".", "-")):
        return None
    return 0.95


def _v_ipv4(text: str) -> float | None:
    return 0.7  # the regex already enforces four octets in 0-255 without leading zeros


_HEX = frozenset("0123456789abcdefABCDEF")


def _v_ipv6(text: str) -> float | None:
    # The regex only has the right *shape*, and "a::b" has it too (it is a valid IPv6 address
    # AND a C++/Rust scoped name). Real addresses carry more digits than that, so require four
    # hex digits in total; this also rejects "::", "::1" and "d::". Then let the standard
    # library check group counts and ranges.
    if sum(c in _HEX for c in text) < 4:
        return None
    try:
        ipaddress.IPv6Address(text)
    except ValueError:
        return None
    return 0.65


# --------------------------------------------------------------------------------------
# Opt-in detectors: ADDRESS and NAME (heuristic, so they are NOT part of the default set)
# --------------------------------------------------------------------------------------
# Unlike a checksum, nothing can *prove* that "Atatürk Mah." is a home address or that
# "Ayşe Örnek" is a person. These two detectors are therefore evidence-weighing heuristics:
# they are off unless asked for (``entities=["NAME", "ADDRESS"]``), and their confidences are
# deliberately low enough that weak evidence needs a cue word to be reported.
_UP = "A-ZÇĞİÖŞÜ"
_WORD = rf"[{_UP}][^\W\d_]*"  # a capitalised (or ALL-CAPS) word; [^\W\d_] = any letter
_NO_LETTER = r"(?![^\W\d_])"  # "the word ends here"
_SEP = r"[ ,]{1,2}"

# Components of a Turkish postal address. Each is "<1-3 capitalised words> <marker>".
# Markers are case-insensitive and cover the abbreviations people really write
# ("Mah.", "Sok.", "Cad.", "Blv."); the [iİ] classes exist because Turkish dotted/dotless I
# does not survive naive case folding.
_MAH = rf"(?:{_WORD} ){{1,2}}(?i:mah(?:alles[iİ])?|mh)\.?{_NO_LETTER}"
_STREET = (
    rf"(?:{_WORD} ){{1,3}}(?i:soka[ğg][ıi]|sokak|sok|sk|cadde(?:si)?|cad|cd|bulvar[ıi]?|blv)"
    rf"\.?{_NO_LETTER}"
)
_NO = r"(?i:kap[ıi] no|numara|no)\s?[:.]?\s?\d{1,4}(?:/\d{1,3}|[A-Z](?![^\W\d_]))?"
_FLAT = r"(?i:daire|kat|d)\s?[:.]?\s?\d{1,3}(?!\d)"
_DISTRICT = rf"{_WORD} ?/ ?{_WORD}"  # "Kadıköy/İstanbul"

_A_MAH = re.compile(r"(?i)mah(?:alles[iİ])?\.?(?![^\W\d_])|mh\.?(?![^\W\d_])")
_A_STREET = re.compile(
    r"(?i)(?:soka[ğg][ıi]|sokak|sok|sk|cadde(?:si)?|cad|cd|bulvar[ıi]?|blv)\.?(?![^\W\d_])"
)
_A_NO = re.compile(r"(?i)(?:kap[ıi] no|numara|no)\s?[:.]?\s?\d")


def _v_address(text: str) -> float | None:
    # How much of an address is there? A neighbourhood + street + door number is a place
    # someone lives; "Atatürk Caddesi" alone is a famous public road, not personal data.
    mah = _A_MAH.search(text) is not None
    street = _A_STREET.search(text) is not None
    number = _A_NO.search(text) is not None
    if number and mah and street:
        return 0.85
    if number and (mah or street):
        return 0.7
    if mah and street:
        return 0.6
    return 0.35  # a single component: only reported next to a cue such as "adres"


# Words that introduce a name ("Sayın Ayşe Örnek", "Müşteri: ...") or label a field. They are
# capitalised often enough to look like the first word of a name, so the pattern refuses to
# START on one; the real name then begins right after the label, and the label is seen as a
# cue word in front of the match instead.
_NAME_LABEL = (
    r"(?!(?i:say[ıi]n|sn|bay|bayan|dr|prof|m[üu][şs]teri|hasta|ad|ad[ıi]|soyad|soyad[ıi]"
    r"|isim|name|customer)" + _NO_LETTER + r")"
)


def _v_name(text: str) -> float | None:
    # Two or three capitalised words are everywhere in prose, so shape alone earns only 0.3
    # (never reported by itself). If the first word is a well-known given name the pair is
    # convincing enough on its own (0.6); a cue word ("Müşteri:", "Ad Soyad:") adds 0.3 more.
    first = _fold(text.split(" ", 1)[0])
    return 0.6 if first in FIRST_NAMES else 0.3


# --------------------------------------------------------------------------------------
# Detector table. The order is the tie-break priority (after confidence and length).
# --------------------------------------------------------------------------------------
_IPV4_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"  # no leading zeros ("01" is rejected)
_H16 = r"[0-9A-Fa-f]{1,4}"

BUILTIN_DETECTORS: tuple[Detector, ...] = (
    Detector(
        "IBAN",
        # TR + 2 check digits + 5 bank + 1 reserved + 16 account = 24 digits, optionally in
        # the printed groups of four ("TR33 0006 1005 1978 6457 8413 26").
        r"[Tt][Rr](?<![A-Za-z0-9][Tt][Rr])\d{2}(?: ?\d{4}){5} ?\d{2}(?![A-Za-z0-9])",
        _v_iban,
        _cue(r"iban|hesap|havale|eft(?![a-z])|swift"),
    ),
    Detector(
        "EMAIL",
        # Deliberately practical rather than RFC 5322 complete. The look-behind stops a match
        # from starting in the middle of a word, which keeps scanning linear in text size.
        r"[A-Za-z0-9](?<![A-Za-z0-9._%+-][A-Za-z0-9])[A-Za-z0-9._%+-]*@"
        r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}(?![A-Za-z0-9-])",
        _v_email,
        _cue(r"e-?posta|mail|iletisim"),
    ),
    Detector(
        "CREDIT_CARD",
        # Contiguous 13-19 digits, or the usual printed groupings (4-4-4-n with spaces or
        # hyphens, and the Amex 4-6-5). Restricting the separated forms to real groupings
        # stops the pattern from swallowing "<TCKN> <two more digits>".
        # First four digits are factored out of the alternatives (fewer steps per position).
        r"\d" + _AFTER_FIRST_DIGIT + r"\d{3}(?:-\d{4}-\d{4}-\d{1,7}| \d{4} \d{4} \d{1,7}"
        r"|-\d{6}-\d{5}| \d{6} \d{5}|\d{9,15})" + _NUM_R,
        _v_card,
        _cue(r"kart|card|visa|mastercard|troy|amex|cvv|pan(?![a-z])"),
    ),
    Detector(
        "TCKN",
        r"[1-9]" + _AFTER_FIRST_DIGIT + r"\d{10}" + _NUM_R,
        _v_tckn,
        _cue(r"tc(?![a-z])|t\.c\.|tckn|kimlik|vatandas|nufus|national id"),
    ),
    Detector(
        "VKN",
        r"\d" + _AFTER_FIRST_DIGIT + r"\d{9}" + _NUM_R,
        _v_vkn,
        _cue(r"vkn|vergi|tax (?:id|no|number)"),
    ),
    Detector(
        "PHONE",
        # [optional +90 / 0090 / 0] then a 3-digit area-or-operator code starting 2-5
        # (mobile is 5xx; landlines are 2xx/3xx/4xx), then 3+2+2 digits.
        # Format only: this does NOT check the operator allocation table.
        r"(?=[+(\d])(?<![\w+])\(?(?:(?:\+|00)90[ .-]?|0 ?)?\(?[2-5]\d{2}\)?[ .-]?\d{3}"
        r"[ .-]?\d{2}[ .-]?\d{2}" + _NUM_R,
        _v_phone,
        _cue(r"tel(?![a-z])|telefon|tlf|gsm|cep|phone|mobil|whatsapp|iletisim|faks?(?![a-z])"),
    ),
    Detector(
        "PLATE",
        # Province code 01-81, then 1-3 letters (Turkish plates never use Q, W, X or the
        # non-ASCII letters), then 2-4 digits. Upper case only: "34 abc 123" in prose is
        # far more likely to be something else. The look-behind also rejects a preceding "-":
        # without it the "01T12" inside every ISO timestamp (2024-05-01T12:30:45) is a
        # candidate, which made this detector fire on nearly every log line.
        r"(?=\d)(?<![\w-])(?:0[1-9]|[1-7]\d|8[01]) ?[A-PR-VYZ]{1,3} ?\d{2,4}(?!\w)",
        _v_plate,
        _cue(r"plaka|plate|arac|vehicle|ruhsat"),
    ),
    Detector(
        "IPV4",
        rf"(?=\d)(?<![\d.])(?:{_IPV4_OCTET}\.){{3}}{_IPV4_OCTET}(?!\d)(?!\.\d)",
        _v_ipv4,
        _cue(r"ip(?![a-z])|adres|address|host|client|server|sunucu|remote"),
    ),
    Detector(
        "IPV6",
        # Two shapes: eight full groups, or a "::" compressed form. Requiring one of the two
        # means that timestamps like 12:30:45 never even become candidates.
        rf"(?=[0-9A-Fa-f:])(?<![0-9A-Za-z:.])(?:(?:{_H16}:){{7}}{_H16}"
        rf"|(?:{_H16}(?::{_H16}){{0,6}})?::(?:{_H16}(?::{_H16}){{0,6}})?)(?![0-9A-Za-z:])",
        _v_ipv6,
        _cue(r"ip(?![a-z])|adres|address|host|client|server|sunucu|remote"),
    ),
)

OPTIONAL_DETECTORS: tuple[Detector, ...] = (
    Detector(
        "ADDRESS",
        rf"(?<![^\W\d_])(?:{_MAH}(?:{_SEP}{_STREET})?|{_STREET})"
        rf"(?:{_SEP}{_NO})?(?:{_SEP}{_FLAT})?(?:{_SEP}{_DISTRICT})?",
        _v_address,
        _cue(r"adres|address|teslimat|ikamet|mahalle"),
    ),
    Detector(
        "NAME",
        # The look-behind matters: without it a rejected "AHMET YILMAZ" would be retried one
        # character later as "HMET YILMAZ" (the scanner moves on by one after a rejection).
        rf"(?<![^\W\d_]){_NAME_LABEL}{_WORD}(?: {_WORD}){{1,2}}",
        _v_name,
        _cue(
            r"ad soyad|adi soyadi|isim|musteri|sayin|sn\.|hasta|name|customer|yetkili|kisi"
            r"|sahibi|dr\.|prof"
        ),
    ),
)

ALL_DETECTORS: tuple[Detector, ...] = BUILTIN_DETECTORS + OPTIONAL_DETECTORS

# ENTITY_TYPES is the default set (what ``entities=None`` means). The heuristic types have to
# be requested by name, so that upgrading never changes what an existing call masks.
ENTITY_TYPES: tuple[str, ...] = tuple(d.name for d in BUILTIN_DETECTORS)
OPTIONAL_ENTITY_TYPES: tuple[str, ...] = tuple(d.name for d in OPTIONAL_DETECTORS)
CUSTOM_TYPE = "CUSTOM"  # type reported for denylist hits


def normalize_entities(entities: Iterable[str] | None) -> frozenset[str] | None:
    """Validate and upper-case an ``entities`` argument; ``None`` means "all"."""
    if entities is None:
        return None
    if isinstance(entities, str):  # a bare "TCKN" would otherwise iterate as T, C, K, N
        entities = [entities]
    wanted = frozenset(e.upper() for e in entities)
    valid = ENTITY_TYPES + OPTIONAL_ENTITY_TYPES
    unknown = wanted - set(valid)
    if unknown:
        raise ValueError(
            f"unknown entity type(s): {', '.join(sorted(unknown))}; valid types: {', '.join(valid)}"
        )
    return wanted


# --------------------------------------------------------------------------------------
# Scanner
# --------------------------------------------------------------------------------------
# Cheap, C-speed "could this detector possibly match this text?" checks. A detector listed
# here is left out of the regex for texts that fail its check, which removes two of the nine
# alternatives from the per-character work for almost every log line.
_ADDRESS_HINT = re.compile(r"(?i)mah|soka|sok\.|\bsk\b|cadde|cad\.|\bcd\b|bulvar|blv")

_NEEDS: dict[str, Callable[[str], bool]] = {
    "EMAIL": lambda t: "@" in t,
    # an IPv6 address has either a "::" or all seven colons of the full form
    "IPV6": lambda t: "::" in t or t.count(":") >= 7,
    # an address needs a street/neighbourhood marker word or abbreviation somewhere
    "ADDRESS": lambda t: _ADDRESS_HINT.search(t) is not None,
}


class Scanner:
    """Compiles a set of detectors into one regex and scans text in a single pass."""

    def __init__(self, detectors: Sequence[Detector], denylist: Sequence[str] = ()) -> None:
        dets = list(detectors)
        terms = sorted({t for t in denylist if t}, key=len, reverse=True)
        if terms:
            # Longest first so "Ayşe Yılmaz" wins over "Ayşe"; case-insensitive because names
            # appear in logs as "AYŞE", "ayşe", ...; word boundaries avoid hitting "Ali" in
            # "Alize".
            alternation = "|".join(re.escape(t) for t in terms)
            dets.insert(0, Detector(CUSTOM_TYPE, rf"(?<!\w)(?i:{alternation})(?!\w)", _always))
        self._all = tuple(dets)
        # variant key = names of the conditional detectors that must be active for a text
        self._variants: dict[
            frozenset[str], tuple[re.Pattern[str] | None, tuple[Detector, ...]]
        ] = {}

    def _variant(self, text: str) -> tuple[re.Pattern[str] | None, tuple[Detector, ...]]:
        key = frozenset(d.name for d in self._all if d.name in _NEEDS and _NEEDS[d.name](text))
        variant = self._variants.get(key)
        if variant is None:
            active = tuple(d for d in self._all if d.name not in _NEEDS or d.name in key)
            locator = re.compile("|".join(f"(?:{d.pattern})" for d in active)) if active else None
            variant = self._variants[key] = (locator, active)
        return variant

    def scan(
        self,
        text: str,
        *,
        min_confidence: float = DEFAULT_MIN_CONFIDENCE,
        context: bool = True,
        allow: Callable[[str], bool] | None = None,
    ) -> list[Span]:
        """Return non-overlapping spans, left to right."""
        locator, detectors = self._variant(text)
        if locator is None:
            return []
        search = locator.search
        spans: list[Span] = []
        pos = 0
        while (hit := search(text, pos)) is not None:
            start = hit.start()
            best = self._best_candidate(detectors, text, start, context)
            if best is None or best[0] < min_confidence:
                # Not PII (or not convincing enough). Move one character on rather than to
                # the end of the hit: the digit look-behinds make re-matching inside a digit
                # run impossible, so this costs nothing, and it keeps real candidates that
                # begin inside a rejected one (e.g. an email after "x@@") reachable.
                pos = start + 1
                continue
            confidence, name, end = best
            matched = text[start:end]
            pos = end
            if allow is not None and allow(matched):
                continue
            spans.append(Span(start, end, name, round(confidence, 3), matched))
        return spans

    @staticmethod
    def _best_candidate(
        detectors: tuple[Detector, ...], text: str, start: int, context: bool
    ) -> tuple[float, str, int] | None:
        best: tuple[float, int, int] | None = None  # (confidence, length, -priority)
        chosen: tuple[float, str, int] | None = None
        for priority, det in enumerate(detectors):
            m = det.regex.match(text, start)
            if m is None:
                continue
            base = det.validate(m.group())
            if base is None:
                continue
            end = m.end()
            conf = base
            if context and det.cue is not None and _has_cue(det.cue, text, start, end):
                conf = min(1.0, base + CONTEXT_BOOST)
            # Highest confidence wins; ties go to the longer match, then to the detector
            # listed first (so an IBAN beats a card number it happens to contain).
            key = (conf, end - start, -priority)
            if best is None or key > best:
                best = key
                chosen = (conf, det.name, end)
        return chosen


def _always(_: str) -> float | None:
    return 1.0


def _has_cue(cue: re.Pattern[str], text: str, start: int, end: int) -> bool:
    window = text[max(0, start - _CUE_BEFORE) : start] + "\0" + text[end : end + _CUE_AFTER]
    return cue.search(_fold(window)) is not None


def select_detectors(entities: frozenset[str] | None) -> tuple[Detector, ...]:
    """Detectors for an entity set: ``None`` = the default (non-heuristic) ones."""
    if entities is None:
        return BUILTIN_DETECTORS
    return tuple(d for d in ALL_DETECTORS if d.name in entities)


@lru_cache(maxsize=64)
def get_scanner(entities: frozenset[str] | None) -> Scanner:
    """Cached scanner for a set of entity types (``None`` = all built-in types)."""
    return Scanner(select_detectors(entities))


__all__ = [
    "ALL_DETECTORS",
    "BUILTIN_DETECTORS",
    "CONTEXT_BOOST",
    "CUSTOM_TYPE",
    "DEFAULT_MIN_CONFIDENCE",
    "ENTITY_TYPES",
    "OPTIONAL_DETECTORS",
    "OPTIONAL_ENTITY_TYPES",
    "Detector",
    "Scanner",
    "get_scanner",
    "normalize_entities",
    "select_detectors",
]
