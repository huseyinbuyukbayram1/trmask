"""trmask - Turkey-specific PII detection and masking."""

from __future__ import annotations

from collections.abc import Iterable

from .detectors import DEFAULT_MIN_CONFIDENCE, ENTITY_TYPES, get_scanner, normalize_entities
from .types import Span

__version__ = "0.1.0"


def detect(
    text: str,
    entities: Iterable[str] | None = None,
    *,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    context: bool = True,
) -> list[Span]:
    """Find personal data in ``text`` and return spans ordered by position.

    ``entities`` restricts detection to some types (see ``trmask.ENTITY_TYPES``).
    """
    scanner = get_scanner(normalize_entities(entities))
    return scanner.scan(text, min_confidence=min_confidence, context=context)


__all__ = ["ENTITY_TYPES", "Span", "__version__", "detect"]
