"""Synthetic test data. NOTHING here comes from a real person, company or bank.

The generators go in the *opposite direction* of the validators in ``trmask._checksums``:
they take random digits and *compute* the check digits. They are also written with
different (mathematically equivalent) formulas on purpose, so a mistake in one side is
unlikely to be mirrored in the other:

* TCKN: validator uses ``7*odd - even``; generator uses ``7*odd + 9*even`` and ``8*odd``.
* VKN : validator loops over 0-based ``i``; generator uses 1-based positions ``p``.
* IBAN: validator rearranges and checks ``== 1``; generator appends ``00`` and computes
  ``98 - (n mod 97)`` (the construction described on Wikipedia).

Any valid number *could* coincide with a real one - there are only ~10^9 of them - so treat
the output as test fixtures only. Network addresses use the reserved documentation ranges
(RFC 5737 / RFC 3849) and e-mail addresses use example.* domains.
"""

from __future__ import annotations

import random

# ---------------------------------------------------------------- valid identifiers


def tckn_from_first9(first9: str) -> str:
    """Complete nine digits (first digit 1-9) into a valid TCKN."""
    assert len(first9) == 9
    assert first9[0] != "0"
    d = [int(c) for c in first9]
    odd = d[0] + d[2] + d[4] + d[6] + d[8]
    even = d[1] + d[3] + d[5] + d[7]
    d10 = (7 * odd + 9 * even) % 10  # 9 == -1 (mod 10), so equals (7*odd - even) % 10
    d11 = (8 * odd) % 10  # sum of first ten digits is congruent to 8*odd (mod 10)
    return first9 + str(d10) + str(d11)


def vkn_from_first9(first9: str) -> str:
    """Complete nine digits into a valid VKN."""
    assert len(first9) == 9
    total = 0
    for p in range(1, 10):  # 1-based position
        a = (int(first9[p - 1]) + 10 - p) % 10
        b = (a * 2 ** (10 - p)) % 9
        if a != 0 and b == 0:
            b = 9
        total += b
    return first9 + str((10 - total % 10) % 10)


def iban_from_parts(bank5: str, account16: str, *, reserved: str = "0") -> str:
    """Build a compact Turkish IBAN: TR + check + bank(5) + reserved(1) + account(16)."""
    assert (len(bank5), len(account16), len(reserved)) == (5, 16, 1)
    bban = bank5 + reserved + account16
    # "TR" -> 29 27 (T=29, R=27); append "00" as a placeholder for the check digits.
    remainder = int(bban + "2927" + "00") % 97
    check = 98 - remainder
    return f"TR{check:02d}{bban}"


def group_iban(iban: str) -> str:
    """'TR33...' -> 'TR33 0006 ...' (groups of four, last group of two)."""
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))


def luhn_complete(payload: str) -> str:
    """Append the Luhn check digit to ``payload``."""
    total = 0
    for i, ch in enumerate(reversed(payload)):
        n = int(ch)
        if i % 2 == 0:  # the payload's last digit sits next to the check digit -> doubled
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return payload + str((10 - total % 10) % 10)


# ---------------------------------------------------------------- independent oracles
# Second implementations used only to double-check ``trmask._checksums`` in tests.


def oracle_tckn(value: str) -> bool:
    if len(value) != 11 or not value.isascii() or not value.isdigit() or value[0] == "0":
        return False
    return tckn_from_first9(value[:9]) == value


def oracle_vkn(value: str) -> bool:
    if len(value) != 10 or not value.isascii() or not value.isdigit():
        return False
    return vkn_from_first9(value[:9]) == value


def oracle_tr_iban(value: str) -> bool:
    s = value.replace(" ", "")
    if len(s) != 26 or not s.startswith("TR") or not s[2:].isascii() or not s[2:].isdigit():
        return False
    return iban_from_parts(s[4:9], s[10:], reserved=s[9]) == s


def looks_like_unix_timestamp(value: str) -> bool:
    """10-digit numbers in [1.4e9, 2.0e9): Unix seconds from mid-2014 to 2033."""
    return 1_400_000_000 <= int(value) < 2_000_000_000


def oracle_luhn(value: str) -> bool:
    return bool(value) and value.isdigit() and luhn_complete(value[:-1]) == value


# ---------------------------------------------------------------- random draws


def digits(rng: random.Random, n: int, *, first_nonzero: bool = False) -> str:
    out = [rng.choice("0123456789") for _ in range(n)]
    if first_nonzero:
        out[0] = rng.choice("123456789")
    return "".join(out)


def random_tckn(rng: random.Random) -> str:
    return tckn_from_first9(digits(rng, 9, first_nonzero=True))


def random_vkn(rng: random.Random) -> str:
    return vkn_from_first9(digits(rng, 9))


def random_iban(rng: random.Random) -> str:
    return iban_from_parts(digits(rng, 5), digits(rng, 16))


def random_card(rng: random.Random, scheme: str | None = None) -> str:
    scheme = scheme or rng.choice(["visa", "mastercard", "amex", "troy"])
    if scheme == "visa":
        return luhn_complete("4" + digits(rng, 14))
    if scheme == "mastercard":
        return luhn_complete(rng.choice(["51", "52", "53", "54", "55"]) + digits(rng, 13))
    if scheme == "amex":
        return luhn_complete(rng.choice(["34", "37"]) + digits(rng, 12))
    return luhn_complete("9792" + digits(rng, 11))  # Troy, 16 digits


def format_card(number: str, style: str) -> str:
    if style == "compact":
        return number
    sep = " " if style == "spaces" else "-"
    if len(number) == 15:  # Amex prints as 4-6-5
        return sep.join([number[:4], number[4:10], number[10:]])
    return sep.join(number[i : i + 4] for i in range(0, len(number), 4))


def random_phone(rng: random.Random, style: str | None = None) -> str:
    """A random Turkish-shaped phone number (format only, not a real allocation)."""
    style = style or rng.choice(["intl", "intl_compact", "national", "paren", "bare_sep"])
    area = rng.choice("5") + digits(rng, 2)
    a, b, c = digits(rng, 3), digits(rng, 2), digits(rng, 2)
    if style == "intl":
        return f"+90 {area} {a} {b} {c}"
    if style == "intl_compact":
        return f"+90{area}{a}{b}{c}"
    if style == "national":
        return f"0{area} {a} {b} {c}"
    if style == "paren":
        return f"0 ({area}) {a} {b} {c}"
    if style == "dash":
        return f"0{area}-{a}-{b}-{c}"
    return f"{area} {a} {b} {c}"  # bare_sep


def random_plate(rng: random.Random) -> str:
    province = f"{rng.randint(1, 81):02d}"
    letters = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVYZ") for _ in range(rng.randint(1, 3)))
    return f"{province} {letters} {digits(rng, rng.randint(2, 4))}"


def random_email(rng: random.Random) -> str:
    name = "".join(rng.choice("abcdefghijklmnoprstuvyz") for _ in range(rng.randint(3, 9)))
    return f"{name}{rng.randint(1, 99)}@{rng.choice(['example.com', 'example.org', 'mail.test'])}"


def random_ipv4(rng: random.Random) -> str:
    net = rng.choice(["192.0.2", "198.51.100", "203.0.113"])  # RFC 5737 documentation ranges
    return f"{net}.{rng.randint(1, 254)}"


def random_ipv6(rng: random.Random) -> str:
    return f"2001:db8::{rng.randint(1, 0xFFFF):x}"  # RFC 3849 documentation prefix


# ---------------------------------------------------------------- corruption


def change_digit(value: str, index: int, new_digit: str) -> str:
    """Replace the digit at ``index``; ``new_digit`` must differ from the old one."""
    assert value[index] != new_digit
    return value[:index] + new_digit + value[index + 1 :]
