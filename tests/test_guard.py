from __future__ import annotations

import asyncio
import random
from collections.abc import Iterator
from typing import Any

import pytest

from tests import generators as gen
from trmask import LLMGuard, Masker

RNG = random.Random(21)


def fake_llm(prompt: str, *, shout: bool = False) -> str:
    """Stand-in for an SDK call. It records what it was sent and echoes tokens back."""
    fake_llm.seen.append(prompt)  # type: ignore[attr-defined]
    answer = f"Özet: {prompt}"
    return answer.upper() if shout else answer


fake_llm.seen = []  # type: ignore[attr-defined]


class TestWrap:
    def test_the_model_never_sees_personal_data_and_the_user_gets_it_back(self) -> None:
        tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
        seen: list[str] = []

        def llm(prompt: str) -> str:
            seen.append(prompt)
            return f"Tamam. Kayıt: {prompt}"

        safe = LLMGuard().wrap(llm)
        answer = safe(f"{email} adresli kullanıcının TC: {tckn} kaydını özetle")

        assert seen == ["<EMAIL_1> adresli kullanıcının TC: <TCKN_1> kaydını özetle"]
        assert tckn not in seen[0]
        assert email not in seen[0]
        assert answer == f"Tamam. Kayıt: {email} adresli kullanıcının TC: {tckn} kaydını özetle"

    def test_extra_arguments_and_metadata_are_forwarded(self) -> None:
        guard = LLMGuard()
        safe = guard.wrap(fake_llm)
        assert safe.__name__ == "fake_llm"
        assert safe("merhaba", shout=True) == "ÖZET: MERHABA"

    def test_works_as_a_decorator(self) -> None:
        guard = LLMGuard()

        @guard.wrap
        def ask(prompt: str) -> str:
            return prompt

        tckn = gen.random_tckn(RNG)
        assert ask(f"TC {tckn}") == f"TC {tckn}"

    def test_tokens_are_consistent_across_calls_of_one_guard(self) -> None:
        guard = LLMGuard()
        tckn = gen.random_tckn(RNG)
        assert guard.mask_prompt(f"a {tckn}") == "a <TCKN_1>"
        assert guard.mask_prompt(f"b {tckn}") == "b <TCKN_1>"

    def test_answer_that_invents_unknown_tokens_is_left_alone(self) -> None:
        safe = LLMGuard().wrap(lambda prompt: "see <TCKN_7> and <b>bold</b>")
        assert safe("hi") == "see <TCKN_7> and <b>bold</b>"

    def test_non_string_answer_is_a_clear_error(self) -> None:
        safe = LLMGuard().wrap(lambda prompt: {"text": prompt})  # type: ignore[arg-type,return-value]
        with pytest.raises(TypeError, match="returned dict, expected str"):
            safe("hi")

    def test_wrap_rejects_coroutine_functions(self) -> None:
        async def ask(prompt: str) -> str:
            return prompt

        with pytest.raises(TypeError, match="wrap_async"):
            LLMGuard().wrap(ask)  # type: ignore[arg-type]


class TestAsync:
    def test_wrap_async(self) -> None:
        tckn = gen.random_tckn(RNG)
        seen: list[str] = []

        async def ask(prompt: str, *, suffix: str = "") -> str:
            seen.append(prompt)
            await asyncio.sleep(0)
            return prompt + suffix

        safe = LLMGuard().wrap_async(ask)
        assert asyncio.run(safe(f"TC {tckn}", suffix="!")) == f"TC {tckn}!"
        assert seen == ["TC <TCKN_1>"]


class TestConfiguration:
    def test_custom_masker_is_used_but_always_tokenizes(self) -> None:
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        guard = LLMGuard(Masker(mode="redact", allowlist=[a]))
        assert guard.mask_prompt(f"{a} {b}") == f"{a} <TCKN_1>"

    def test_masker_options_can_be_passed_directly(self) -> None:
        guard = LLMGuard(entities=["EMAIL"], denylist=["Falcon"])
        tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
        assert guard.mask_prompt(f"{tckn} {email} Falcon") == f"{tckn} <EMAIL_1> <CUSTOM_1>"

    def test_masker_and_options_together_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="either"):
            LLMGuard(Masker(), entities=["EMAIL"])

    def test_clear_forgets_everything(self) -> None:
        guard = LLMGuard()
        masked = guard.mask_prompt(f"TC {gen.random_tckn(RNG)}")
        guard.clear()
        assert guard.unmask(masked) == masked  # nothing left to restore
        assert guard.mask_prompt(f"TC {gen.random_tckn(RNG)}") == "TC <TCKN_1>"


class TestMessages:
    def test_chat_messages(self) -> None:
        tckn = gen.random_tckn(RNG)
        guard = LLMGuard()
        original: list[dict[str, Any]] = [
            {"role": "system", "content": "Sen bir asistansın."},
            {"role": "user", "content": f"TC {tckn}"},
            {"role": "user", "content": [{"type": "text", "text": f"TC {tckn}"}]},
        ]
        masked = guard.mask_messages(original)
        assert masked[0] == original[0]
        assert masked[1] == {"role": "user", "content": "TC <TCKN_1>"}
        assert masked[2] == original[2]  # structured content passes through untouched
        assert original[1]["content"] == f"TC {tckn}"  # input is not mutated
        assert masked[2] is not original[2]  # but we return copies


class TestStreaming:
    def _guard_with_token(self) -> tuple[LLMGuard, str, str]:
        guard = LLMGuard()
        tckn = gen.random_tckn(RNG)
        token = guard.mask_prompt(tckn)
        assert token == "<TCKN_1>"
        return guard, token, tckn

    def test_token_split_across_chunks(self) -> None:
        guard, _, tckn = self._guard_with_token()
        chunks = ["Kimlik: <TC", "KN_", "1> geçerli", "."]
        assert "".join(guard.unmask_stream(chunks)) == f"Kimlik: {tckn} geçerli."

    def test_character_by_character(self) -> None:
        guard, token, tckn = self._guard_with_token()
        text = f"a {token} b {token}"
        assert "".join(guard.unmask_stream(iter(text))) == f"a {tckn} b {tckn}"

    def test_plain_angle_brackets_are_not_held_back_forever(self) -> None:
        guard, _, _ = self._guard_with_token()
        chunks = ["x < y and ", "z"]
        assert "".join(guard.unmask_stream(chunks)) == "x < y and z"

    def test_unterminated_token_at_the_end_is_flushed(self) -> None:
        guard, _, _ = self._guard_with_token()
        assert "".join(guard.unmask_stream(["end <TCK"])) == "end <TCK"

    def test_very_long_unclosed_bracket_is_released(self) -> None:
        guard, _, _ = self._guard_with_token()
        pieces = list(guard.unmask_stream(["<" + "a" * 100, "tail"]))
        assert "".join(pieces) == "<" + "a" * 100 + "tail"
        assert len(pieces) >= 2  # was flushed early rather than buffered to the end

    def test_it_is_lazy(self) -> None:
        guard, _, _ = self._guard_with_token()
        consumed: list[int] = []

        def source() -> Iterator[str]:
            for i in range(3):
                consumed.append(i)
                yield f"{i} "

        out = guard.unmask_stream(source())
        assert consumed == []
        next(out)
        assert consumed == [0]
