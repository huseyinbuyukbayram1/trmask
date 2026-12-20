"""The configurable :class:`Masker` and the module-level convenience functions."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

from .detectors import (
    BUILTIN_DETECTORS,
    DEFAULT_MIN_CONFIDENCE,
    Scanner,
    get_scanner,
    normalize_entities,
)
from .masking import MODES, TokenVault, build_replacer
from .types import Span


def _loose(text: str) -> str:
    return "".join(c for c in text if c.isalnum()).upper()


class Masker:
    """Configurable detector + masker.

    Parameters
    ----------
    entities:
        Restrict to these types (``None`` = all). See ``trmask.ENTITY_TYPES``.
    mode:
        Default mode for :meth:`mask`: ``"redact"``, ``"partial"`` or ``"tokenize"``.
    min_confidence:
        Spans below this confidence are ignored (default 0.5).
    context:
        Use nearby cue words ("TC", "IBAN", "tel", ...) to raise confidence.
    allowlist:
        Values that must never be masked: plain strings (compared ignoring spaces, dashes and
        case) or compiled regexes (``fullmatch`` against the detected text). Typical use:
        a public test number, your own support phone line.
    denylist:
        Literal strings that must always be masked (reported as type ``CUSTOM``), e.g. names
        or internal project code names. Matched case-insensitively on word boundaries.
    vault:
        :class:`~trmask.masking.TokenVault` for ``tokenize`` mode; a fresh in-memory one is
        created if omitted.
    partial_keep:
        How many leading and trailing characters ``partial`` mode leaves visible.
    """

    def __init__(
        self,
        entities: Iterable[str] | None = None,
        mode: str = "redact",
        *,
        min_confidence: float = DEFAULT_MIN_CONFIDENCE,
        context: bool = True,
        allowlist: Iterable[str | re.Pattern[str]] = (),
        denylist: Iterable[str] = (),
        vault: TokenVault | None = None,
        partial_keep: int = 2,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}; choose one of: {', '.join(MODES)}")
        if not 0.0 <= min_confidence <= 1.0:
            raise ValueError("min_confidence must be between 0 and 1")
        if partial_keep < 0:
            raise ValueError("partial_keep must be >= 0")
        wanted = normalize_entities(entities)
        deny = [t for t in denylist if t]
        # Without a denylist we can share the cached, pre-compiled scanner for this entity set.
        self._scanner = (
            Scanner([d for d in BUILTIN_DETECTORS if wanted is None or d.name in wanted], deny)
            if deny
            else get_scanner(wanted)
        )
        self.mode = mode
        self.min_confidence = min_confidence
        self.context = context
        self.partial_keep = partial_keep
        self.vault = vault if vault is not None else TokenVault()

        allow = list(allowlist)
        self._allow_loose = {_loose(a) for a in allow if isinstance(a, str)}
        self._allow_patterns = [a for a in allow if isinstance(a, re.Pattern)]
        self._allow = self._is_allowed if allow else None

    def _is_allowed(self, text: str) -> bool:
        return _loose(text) in self._allow_loose or any(
            p.fullmatch(text) for p in self._allow_patterns
        )

    # -- API -----------------------------------------------------------------------
    def detect(self, text: str) -> list[Span]:
        """Return the spans that would be masked."""
        return self._scanner.scan(
            text, min_confidence=self.min_confidence, context=self.context, allow=self._allow
        )

    def mask(self, text: str, mode: str | None = None) -> str:
        """Return ``text`` with every detected span replaced according to ``mode``."""
        spans = self.detect(text)
        if not spans:  # the overwhelmingly common case for logs: no copy, no join
            return text
        replace = build_replacer(mode or self.mode, self.vault, self.partial_keep)
        pieces: list[str] = []
        cursor = 0
        for s in spans:
            pieces.append(text[cursor : s.start])
            pieces.append(replace(s.type, s.text))
            cursor = s.end
        pieces.append(text[cursor:])
        return "".join(pieces)

    def mask_lines(self, lines: Iterable[str], mode: str | None = None) -> Iterator[str]:
        """Lazily mask an iterable of lines (e.g. an open file) in constant memory.

        Lines are independent: personal data never spans a newline in the formats we detect.
        """
        replace_mode = mode or self.mode
        for line in lines:
            yield self.mask(line, replace_mode)

    def unmask(self, text: str) -> str:
        """Restore tokens produced by ``tokenize`` mode using this masker's vault."""
        return self.vault.unmask(text)


def mask(
    text: str,
    entities: Iterable[str] | None = None,
    mode: str = "redact",
    *,
    vault: TokenVault | None = None,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    context: bool = True,
) -> str:
    """One-shot masking with default settings.

    In ``tokenize`` mode pass your own ``vault`` if you want to reverse the tokens later;
    otherwise the mapping is discarded together with the return value.
    """
    return Masker(entities, mode, vault=vault, min_confidence=min_confidence, context=context).mask(
        text
    )
