"""LLMGuard: keep personal data out of prompts, put it back into answers.

The guard has no idea which LLM SDK you use and imports none. It only wraps a function that
takes a prompt string and returns an answer string::

    guard = LLMGuard()
    safe_ask = guard.wrap(my_llm_call)        # my_llm_call(prompt: str, ...) -> str
    answer = safe_ask("TC 12345678950 için başvuruyu özetle")

Flow: prompt -> tokenize (``<TCKN_1>``) -> your function -> answer -> restore tokens.
The model only ever sees tokens; the mapping stays in this process's memory.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Iterator
from typing import Any, Concatenate, ParamSpec

from .core import Masker
from .masking import TokenVault

P = ParamSpec("P")

# Longest plausible token is "<CREDIT_CARD_123456>" (20 chars); keep generous headroom.
_MAX_TOKEN_LEN = 40


class LLMGuard:
    """Mask prompts before they leave your process and unmask what comes back.

    Parameters
    ----------
    masker:
        A configured :class:`~trmask.Masker` (allowlist, denylist, entities, ...). Its mode is
        ignored: the guard always tokenises, because only tokens can be restored.
        If omitted, a default Masker is created from ``entities`` / ``masker_options``.
    """

    def __init__(
        self,
        masker: Masker | None = None,
        *,
        entities: Iterable[str] | None = None,
        **masker_options: Any,
    ) -> None:
        if masker is not None and (entities is not None or masker_options):
            raise ValueError("pass either a ready-made masker or masker options, not both")
        self.masker = (
            masker if masker is not None else Masker(entities, "tokenize", **masker_options)
        )

    @property
    def vault(self) -> TokenVault:
        return self.masker.vault

    # -- primitives ----------------------------------------------------------------
    def mask_prompt(self, prompt: str) -> str:
        """Replace personal data in ``prompt`` with tokens."""
        return self.masker.mask(prompt, mode="tokenize")

    def mask_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Mask the ``content`` of chat-style messages (``[{"role": ..., "content": ...}]``).

        Returns new dicts; only string contents are touched (lists of content parts, as used
        for images/tools, are passed through unchanged - mask their text yourself).
        """
        out = []
        for message in messages:
            content = message.get("content")
            out.append(
                {**message, "content": self.mask_prompt(content)}
                if isinstance(content, str)
                else dict(message)
            )
        return out

    def unmask(self, text: str) -> str:
        """Restore tokens in a model answer. Tokens the guard never issued are left alone."""
        return self.vault.unmask(text)

    def unmask_stream(self, chunks: Iterable[str]) -> Iterator[str]:
        """Unmask a streamed answer chunk by chunk.

        A token such as ``<TCKN_1>`` can arrive split across chunks (``"<TC"``, ``"KN_1>"``).
        Text from the last ``<`` onwards is held back until the token is complete, or until it
        is clear it never will be (a ``>`` appears, or it grows too long).
        """
        pending = ""
        for chunk in chunks:
            pending += chunk
            cut = pending.rfind("<")
            if cut != -1 and ">" not in pending[cut:] and len(pending) - cut <= _MAX_TOKEN_LEN:
                ready, pending = pending[:cut], pending[cut:]
            else:
                ready, pending = pending, ""
            if ready:
                yield self.unmask(ready)
        if pending:
            yield self.unmask(pending)

    def clear(self) -> None:
        """Forget every mapping (e.g. at the end of a user session)."""
        self.vault.clear()

    # -- wrappers ------------------------------------------------------------------
    def wrap(self, fn: Callable[Concatenate[str, P], str]) -> Callable[Concatenate[str, P], str]:
        """Wrap ``fn(prompt, *args, **kwargs) -> str`` so it never sees personal data.

        The first positional argument is the prompt. If your SDK takes something else, put a
        small adapter in between: ``guard.wrap(lambda p: client.ask(p).text)``.
        """
        if inspect.iscoroutinefunction(fn):
            raise TypeError("fn is async; use LLMGuard.wrap_async instead")

        @functools.wraps(fn)
        def wrapper(prompt: str, /, *args: P.args, **kwargs: P.kwargs) -> str:
            answer = fn(self.mask_prompt(prompt), *args, **kwargs)
            return self._unmask_answer(answer)

        return wrapper

    def wrap_async(
        self, fn: Callable[Concatenate[str, P], Awaitable[str]]
    ) -> Callable[Concatenate[str, P], Coroutine[Any, Any, str]]:
        """Async twin of :meth:`wrap` for ``async def fn(prompt, ...) -> str``."""

        @functools.wraps(fn)
        async def wrapper(prompt: str, /, *args: P.args, **kwargs: P.kwargs) -> str:
            answer = await fn(self.mask_prompt(prompt), *args, **kwargs)
            return self._unmask_answer(answer)

        return wrapper

    def _unmask_answer(self, answer: object) -> str:
        if not isinstance(answer, str):
            raise TypeError(
                f"the wrapped function returned {type(answer).__name__}, expected str; "
                "adapt it so it returns the answer text"
            )
        return self.unmask(answer)
