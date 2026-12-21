"""trmask - Turkey-specific PII detection and masking.

Quick start::

    import trmask

    trmask.mask("TC: 12345678950", mode="partial")   # -> "TC: 12*******50"
"""

from __future__ import annotations

from collections.abc import Iterable

from .core import Masker, mask
from .detectors import (
    DEFAULT_MIN_CONFIDENCE,
    ENTITY_TYPES,
    OPTIONAL_ENTITY_TYPES,
    get_scanner,
    normalize_entities,
)
from .guard import LLMGuard
from .masking import TokenVault
from .types import Span

__version__ = "0.2.0"


def detect(
    text: str,
    entities: Iterable[str] | None = None,
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    context: bool = True,
) -> list[Span]:
    """Find personal data in ``text`` and return spans ordered by position.

    ``entities`` restricts detection to some types (``trmask.ENTITY_TYPES`` are the default;
    ``trmask.OPTIONAL_ENTITY_TYPES`` - NAME, ADDRESS - must be requested by name).
    """
    scanner = get_scanner(normalize_entities(entities))
    return scanner.scan(text, min_confidence=min_confidence, context=context)


__all__ = [
    "ENTITY_TYPES",
    "OPTIONAL_ENTITY_TYPES",
    "LLMGuard",
    "Masker",
    "Span",
    "TokenVault",
    "__version__",
    "detect",
    "mask",
]
