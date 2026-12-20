"""Public data types."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Span:
    """One detected piece of personal data.

    ``start``/``end`` are character offsets into the scanned text, so
    ``text[span.start:span.end] == span.text``. ``confidence`` is in ``[0, 1]``.
    """

    start: int
    end: int
    type: str
    confidence: float
    text: str
