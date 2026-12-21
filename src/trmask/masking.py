"""Masking strategies: redact, partial and reversible tokenisation."""

from __future__ import annotations

import ipaddress
import json
import os
import re
from collections.abc import Callable
from pathlib import Path

MODES = ("redact", "partial", "tokenize")

# <TYPE_N>  - TYPE may itself contain underscores (CREDIT_CARD), N is the running number.
TOKEN_RE = re.compile(r"<([A-Z][A-Z0-9_]*)_(\d+)>")


def redact(entity_type: str) -> str:
    """``[TCKN]`` - the value is gone for good."""
    return f"[{entity_type}]"


def partial(text: str, keep: int = 2) -> str:
    """Keep the first and last ``keep`` letters/digits, star out the rest.

    Separators (spaces, dashes, ``@``, dots, ...) are preserved so the shape of the value
    stays recognisable: ``12345678950`` -> ``12*******50``. Values with ``2 * keep`` or fewer
    letters/digits are masked completely - showing 4 of 4 characters would reveal everything.
    """
    positions = [i for i, c in enumerate(text) if c.isalnum()]
    # Careful: positions[keep:-keep] would be EMPTY for keep=0 (because -0 == 0), silently
    # masking nothing. Spell the end index out instead.
    hidden = positions if len(positions) <= 2 * keep else positions[keep : len(positions) - keep]
    chars = list(text)
    for i in hidden:
        chars[i] = "*"
    return "".join(chars)


def _loose(text: str) -> str:
    """Upper-case letters and digits only: 'TR33 0006' and 'tr330006' compare equal."""
    return "".join(c for c in text if c.isalnum()).upper()


def canonical_key(entity_type: str, text: str) -> str:
    """Normal form of a value, so the same real value always gets the same token.

    Without this, ``0532 123 45 67`` and ``+905321234567`` (the same person) would receive
    different tokens, and a model could not tell they are one entity.
    """
    if entity_type in ("TCKN", "VKN", "CREDIT_CARD", "IBAN", "PLATE"):
        return _loose(text)
    if entity_type == "PHONE":
        digits = "".join(c for c in text if c.isdigit())
        return digits[-10:]  # drop +90 / 0090 / 0, keep the 10-digit national number
    if entity_type == "IPV6":
        try:
            return ipaddress.IPv6Address(text).compressed
        except ValueError:  # pragma: no cover - the detector only emits valid addresses
            return text.lower()
    if entity_type in ("EMAIL", "CUSTOM"):
        return text.casefold()
    if entity_type in ("NAME", "ADDRESS"):
        return " ".join(text.casefold().split())  # "AYŞE  ÖRNEK" and "Ayşe Örnek" are one
    return text


class TokenVault:
    """In-memory two-way map between real values and tokens like ``<TCKN_1>``.

    * Deterministic: the first distinct TCKN seen becomes ``<TCKN_1>``, the second
      ``<TCKN_2>``; the same value always maps to the same token inside one vault.
    * Reversible: :meth:`unmask` swaps tokens back (the first spelling seen is restored).
    * The mapping lives only in memory unless you call :meth:`save` with a path you choose.
      The saved file contains the real personal data - treat it accordingly.
    """

    def __init__(self) -> None:
        self._forward: dict[tuple[str, str], str] = {}
        self._reverse: dict[str, str] = {}
        self._counters: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._reverse)

    def token_for(self, entity_type: str, text: str) -> str:
        key = (entity_type, canonical_key(entity_type, text))
        token = self._forward.get(key)
        if token is None:
            n = self._counters.get(entity_type, 0) + 1
            self._counters[entity_type] = n
            token = f"<{entity_type}_{n}>"
            self._forward[key] = token
            self._reverse[token] = text
        return token

    def lookup(self, token: str) -> str | None:
        return self._reverse.get(token)

    def unmask(self, text: str) -> str:
        """Replace every known token with its original value; unknown tokens stay as they are."""
        if "<" not in text:  # fast path: nothing that could be a token
            return text
        return TOKEN_RE.sub(lambda m: self._reverse.get(m.group(), m.group()), text)

    def clear(self) -> None:
        self._forward.clear()
        self._reverse.clear()
        self._counters.clear()

    # -- persistence (opt-in, user-chosen path) ------------------------------------
    def save(self, path: str | os.PathLike[str]) -> None:
        """Write the mapping as JSON, readable only by the current user (mode 0600)."""
        payload = json.dumps({"version": 1, "tokens": self._reverse}, ensure_ascii=False, indent=2)
        # os.open with an explicit mode creates the file private from the very first byte;
        # writing first and chmod-ing afterwards would leave a window where it is world-readable.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> TokenVault:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("version") != 1 or not isinstance(data.get("tokens"), dict):
            raise ValueError(f"{path}: not a trmask token map")
        vault = cls()
        for token, original in data["tokens"].items():
            m = TOKEN_RE.fullmatch(token)
            if m is None or not isinstance(original, str):
                raise ValueError(f"{path}: invalid entry {token!r}")
            entity_type, number = m.group(1), int(m.group(2))
            vault._reverse[token] = original
            vault._forward[(entity_type, canonical_key(entity_type, original))] = token
            vault._counters[entity_type] = max(vault._counters.get(entity_type, 0), number)
        return vault


Replacer = Callable[[str, str], str]  # (entity_type, matched_text) -> replacement


def build_replacer(mode: str, vault: TokenVault, keep: int) -> Replacer:
    if mode == "redact":
        return lambda entity_type, _text: redact(entity_type)
    if mode == "partial":
        return lambda _entity_type, text: partial(text, keep)
    if mode == "tokenize":
        return vault.token_for
    raise ValueError(f"unknown mode {mode!r}; choose one of: {', '.join(MODES)}")
