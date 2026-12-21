"""The configurable :class:`Masker` and the module-level convenience functions."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterable, Iterator, Mapping, MutableMapping
from typing import Any

from .detectors import (
    DEFAULT_MIN_CONFIDENCE,
    Scanner,
    get_scanner,
    normalize_entities,
    select_detectors,
)
from .masking import MODES, TokenVault, build_replacer
from .types import Span


def _loose(text: str) -> str:
    return "".join(c for c in text if c.isalnum()).upper()


SECRET_TYPE = "SECRET"  # type reported for values masked because of their key name


def _key_form(key: str) -> str:
    """'api_key', 'apiKey' and 'API-KEY' are the same field: keep letters/digits, fold case."""
    return "".join(c for c in key if c.isalnum()).casefold()


class Masker:
    """Configurable detector + masker.

    Parameters
    ----------
    entities:
        Restrict to these types. ``None`` = the nine default types (``trmask.ENTITY_TYPES``);
        the heuristic ``NAME`` and ``ADDRESS`` types must be requested by name
        (``trmask.OPTIONAL_ENTITY_TYPES``).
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
    secret_keys:
        Field names whose value is masked completely, whatever it looks like (used by
        :meth:`mask_json`). Either an iterable of names (reported as ``SECRET``) or a mapping
        ``{"name": "TYPE"}``. Names are compared ignoring case and ``_ - .`` so ``api_key``,
        ``apiKey`` and ``API-KEY`` are one field.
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
        secret_keys: Iterable[str] | Mapping[str, str] = (),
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
        self._scanner = Scanner(select_detectors(wanted), deny) if deny else get_scanner(wanted)
        self.mode = mode
        self.min_confidence = min_confidence
        self.context = context
        self.partial_keep = partial_keep
        self.vault = vault if vault is not None else TokenVault()

        allow = list(allowlist)
        self._allow_loose = {_loose(a) for a in allow if isinstance(a, str)}
        self._allow_patterns = [a for a in allow if isinstance(a, re.Pattern)]
        self._allow = self._is_allowed if allow else None

        if isinstance(secret_keys, Mapping):
            self._secret_keys = {_key_form(k): t.upper() for k, t in secret_keys.items()}
        else:
            self._secret_keys = {_key_form(k): SECRET_TYPE for k in secret_keys}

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
        return self.mask_spans(text, self.detect(text), mode)

    def mask_spans(self, text: str, spans: list[Span], mode: str | None = None) -> str:
        """Apply masking to spans already returned by :meth:`detect` for this same ``text``.

        Exists so callers that need both the spans (for statistics) and the masked text do
        not have to scan twice.
        """
        mode = self._resolve_mode(mode)  # validate even when there is nothing to mask
        if not spans:  # the overwhelmingly common case for logs: no copy, no join
            return text
        replace = build_replacer(mode, self.vault, self.partial_keep)
        pieces: list[str] = []
        cursor = 0
        for s in spans:
            pieces.append(text[cursor : s.start])
            pieces.append(replace(s.type, s.text))
            cursor = s.end
        pieces.append(text[cursor:])
        return "".join(pieces)

    def _resolve_mode(self, mode: str | None) -> str:
        mode = mode or self.mode
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}; choose one of: {', '.join(MODES)}")
        return mode

    def mask_lines(self, lines: Iterable[str], mode: str | None = None) -> Iterator[str]:
        """Lazily mask an iterable of lines (e.g. an open file) in constant memory.

        Lines are independent: personal data never spans a newline in the formats we detect.
        """
        replace_mode = self._resolve_mode(mode)  # fail now, not on the first next()
        return (self.mask(line, replace_mode) for line in lines)

    def mask_json(
        self,
        data: Any,
        mode: str | None = None,
        *,
        counts: MutableMapping[str, int] | None = None,
    ) -> Any:
        """Mask every string (and integer) inside parsed JSON; keys and structure are kept.

        Why not just ``mask(json.dumps(data))``? Three reasons. (1) Escapes: in the dumped text
        a value like ``"Ay\\u015fe"`` no longer looks like the name it encodes. (2) The *key* is
        evidence: ``{"phone": "5321234567"}`` is a phone number although a bare 10-digit run
        alone is not convincing, so the key name is shown to the detectors as a cue word.
        (3) Some fields are secret whatever they contain (``password``, ``token``): see
        ``secret_keys``. Numbers written as JSON numbers (``{"tc": 12345678950}``) are checked
        too. The input is not modified; a new structure is returned. ``counts`` (optional) is
        incremented per entity type, handy for statistics.
        """
        resolved = self._resolve_mode(mode)
        return self._walk(data, None, False, resolved, counts)

    def _walk(
        self,
        node: Any,
        key: str | None,
        secret: str | bool,
        mode: str,
        counts: MutableMapping[str, int] | None,
    ) -> Any:
        if isinstance(node, dict):
            out: dict[Any, Any] = {}
            for k, v in node.items():
                name = _key_form(k) if isinstance(k, str) else None
                forced = secret or self._secret_keys.get(name, False) if name else secret
                out[k] = self._walk(v, k if isinstance(k, str) else key, forced, mode, counts)
            return out
        if isinstance(node, list | tuple):
            items = [self._walk(v, key, secret, mode, counts) for v in node]
            return items if isinstance(node, list) else tuple(items)
        if isinstance(node, bool) or node is None or isinstance(node, float):
            return node
        if isinstance(node, str | int):
            text = str(node)
            if secret:
                if counts is not None:
                    counts[str(secret)] = counts.get(str(secret), 0) + 1
                # "partial" would leave the first and last two characters of a password
                # readable; for a field that is secret by name, show nothing at all.
                replace = build_replacer(
                    "redact" if mode == "partial" else mode, self.vault, self.partial_keep
                )
                return replace(str(secret), text)
            masked, spans = self._mask_value(text, key, mode)
            if counts is not None:
                for s in spans:
                    counts[s.type] = counts.get(s.type, 0) + 1
            # an integer stays an integer unless something in it was masked
            return masked if spans else node
        return node

    def _mask_value(self, text: str, key: str | None, mode: str) -> tuple[str, list[Span]]:
        """Mask one JSON value, letting its key act as a cue word in front of it."""
        if not text:
            return text, []
        if key is None or not self.context:
            spans = self.detect(text)
        else:
            # Scan "key: value" so the existing cue-word window sees the key, then shift the
            # spans back onto the value. Spans that start inside the key text are dropped.
            prefix = f"{key}: "
            n = len(prefix)
            spans = [
                dataclasses.replace(s, start=s.start - n, end=s.end - n)
                for s in self.detect(prefix + text)
                if s.start >= n
            ]
        return self.mask_spans(text, spans, mode), spans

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
