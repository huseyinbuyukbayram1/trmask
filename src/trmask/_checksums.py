"""Checksum validators for Turkish identifiers and payment data.

Everything here is a pure function over ``str`` and uses only the standard library.

Why checksums matter: a regex such as ``\\d{11}`` matches *every* 11-digit number (order
numbers, timestamps, ...). Real identifiers carry redundancy (check digits), so a random
11-digit number passes the TCKN test only ~1 time in 100. That is the whole idea of this
project: regex finds *candidates*, checksums decide.

Sources (checked while writing this module; see docs/HOW_IT_WORKS.md for worked examples):

* TCKN - 10th digit ``(7 * (d1+d3+d5+d7+d9) - (d2+d4+d6+d8)) mod 10`` and 11th digit
  ``(d1 + ... + d10) mod 10``. Two independent write-ups agree:
  https://www.tcknvkn.com/nasil-calisir and
  https://www.egemeclisi.com/tc-kimlik-numaralarinin-algoritmasi (the latter states the same
  rule as "7 x odd + 9 x even", which is equal mod 10 because 9 == -1 (mod 10)).
* VKN - weighted sum over the first 9 digits, see :func:`vkn_is_valid`. Sources:
  https://www.tcknvkn.com/nasil-calisir and
  https://herokit.lyconiq.com/tr/articles/vkn-validation.html . NOTE: I could not reach a
  primary document from the tax administration (GIB), so this rests on secondary sources.
* IBAN - ISO 13616 / ISO 7064 MOD 97-10 as described in
  https://en.wikipedia.org/wiki/International_Bank_Account_Number ; the Turkish IBAN is 26
  characters: ``TR`` + 2 check digits + 5-digit bank code + 1 reserved ``0`` + 16-char account.
* Luhn - https://en.wikipedia.org/wiki/Luhn_algorithm (standardised in ISO/IEC 7812-1).
"""

from __future__ import annotations

_ASCII_DIGITS = frozenset("0123456789")


def _is_ascii_digits(value: str, length: int) -> bool:
    # ``str.isdigit()`` is True for things like "²" or Arabic-Indic digits, and ``int("٣")``
    # even works. Identifiers are ASCII-only, so check explicitly instead of trusting isdigit().
    return len(value) == length and all(c in _ASCII_DIGITS for c in value)


def tckn_is_valid(value: str) -> bool:
    """Return True if ``value`` is a structurally valid T.C. Kimlik No (11 digits)."""
    if not _is_ascii_digits(value, 11):
        return False
    d = [int(c) for c in value]
    if d[0] == 0:  # the first digit can never be 0
        return False
    odd = d[0] + d[2] + d[4] + d[6] + d[8]  # 1st, 3rd, 5th, 7th, 9th digit
    even = d[1] + d[3] + d[5] + d[7]  # 2nd, 4th, 6th, 8th digit
    # Python's % always returns a non-negative number, so "(7*odd - even) mod 10" needs no
    # special handling for negative intermediate values (unlike C/Java/JS where it would).
    if (odd * 7 - even) % 10 != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def vkn_is_valid(value: str) -> bool:
    """Return True if ``value`` is a structurally valid Vergi Kimlik No (10 digits).

    For each of the first nine digits (position ``i`` = 0..8):

    1. ``tmp = (digit + (9 - i)) mod 10``
    2. ``res = (tmp * 2**(9 - i)) mod 9``; if ``tmp != 0`` and ``res == 0`` then ``res = 9``
    3. add ``res`` to a running sum

    The 10th digit must equal ``(10 - sum mod 10) mod 10``.
    """
    if not _is_ascii_digits(value, 10):
        return False
    total = 0
    for i in range(9):
        tmp = (int(value[i]) + (9 - i)) % 10
        res = (tmp * (1 << (9 - i))) % 9  # 1 << k == 2**k
        # Why the special case: tmp = 9 is a multiple of 9 so res would be 0, which would make
        # it indistinguishable from tmp = 0. The rule maps it to 9 to keep the digits distinct.
        if tmp != 0 and res == 0:
            res = 9
        total += res
    return (10 - total % 10) % 10 == int(value[9])


def iban_mod97_is_valid(value: str) -> bool:
    """ISO 7064 MOD 97-10 check, valid for any country's IBAN (spaces are ignored)."""
    s = value.replace(" ", "").upper()
    if len(s) < 5 or not all(c in _ASCII_DIGITS or "A" <= c <= "Z" for c in s):
        return False
    # Move the first four characters (country code + check digits) to the end ...
    rearranged = s[4:] + s[:4]
    # ... then turn letters into numbers (A=10 ... Z=35). ``int(c, 36)`` does exactly that
    # because base-36 digits are 0-9 followed by a-z.
    as_number = int("".join(str(int(c, 36)) for c in rearranged))
    # Python ints are arbitrary precision, so no need for the "process 9 digits at a time"
    # trick that fixed-width languages need.
    return as_number % 97 == 1


def tr_iban_is_valid(value: str) -> bool:
    """Return True for a Turkish IBAN: ``TR`` + 24 digits (26 chars) with a valid mod-97."""
    s = value.replace(" ", "").upper()
    if len(s) != 26 or not s.startswith("TR") or not _is_ascii_digits(s[2:], 24):
        return False
    return iban_mod97_is_valid(s)


def luhn_is_valid(digits: str) -> bool:
    """Luhn mod-10 check over an all-digit string."""
    if not digits or not all(c in _ASCII_DIGITS for c in digits):
        return False
    total = 0
    # Walk from the right; every second digit (starting with the one next to the check digit)
    # is doubled, and a doubled value above 9 has its digits summed (== subtract 9).
    for i, ch in enumerate(reversed(digits)):
        n = ord(ch) - 48
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def card_is_plausible(digits: str) -> bool:
    """Luhn plus cheap structural checks so random 16-digit numbers are rejected more often.

    * length 13-19 (ISO/IEC 7812 allows up to 19);
    * not a run of one repeated digit (``0000000000000000`` passes Luhn);
    * leading digit 2-6 (Mastercard 2/5, Visa 4, Amex 3, Discover/UnionPay 6) or the Turkish
      domestic Troy scheme, whose numbers start with ``9792``.
    This is deliberately not an exhaustive BIN table: unknown schemes are simply not matched.
    """
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    if not ("2" <= digits[0] <= "6" or digits.startswith("9792")):
        return False
    return luhn_is_valid(digits)
