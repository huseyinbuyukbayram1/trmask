from __future__ import annotations

import random
import re
from collections.abc import Iterator

import pytest

import trmask
from tests import generators as gen
from trmask import Masker, TokenVault

RNG = random.Random(11)


class TestConfiguration:
    def test_defaults_mask_every_detected_type(self) -> None:
        tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
        assert Masker().mask(f"{tckn} {email}") == "[TCKN] [EMAIL]"

    def test_entities_restrict_what_is_masked(self) -> None:
        tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
        assert Masker(entities=["EMAIL"]).mask(f"{tckn} {email}") == f"{tckn} [EMAIL]"

    def test_default_mode_and_per_call_override(self) -> None:
        tckn = gen.random_tckn(RNG)
        m = Masker(mode="partial")
        assert m.mask(tckn) == f"{tckn[:2]}{'*' * 7}{tckn[-2:]}"
        assert m.mask(tckn, mode="redact") == "[TCKN]"

    def test_min_confidence(self) -> None:
        vkn = gen.vkn_from_first9("314159265")
        assert Masker().mask(f"x {vkn}") == "x [VKN]"
        assert Masker(min_confidence=0.6).mask(f"x {vkn}") == f"x {vkn}"
        assert Masker(min_confidence=0.6).mask(f"VKN {vkn}") == "VKN [VKN]"

    def test_context_flag(self) -> None:
        vkn = gen.vkn_from_first9("314159265")
        assert Masker(min_confidence=0.6, context=False).mask(f"VKN {vkn}") == f"VKN {vkn}"

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"mode": "shout"}, "unknown mode"),
            ({"min_confidence": 1.5}, "min_confidence"),
            ({"partial_keep": -1}, "partial_keep"),
            ({"entities": ["NOPE"]}, "unknown entity"),
        ],
    )
    def test_invalid_configuration_fails_fast(
        self, kwargs: dict[str, object], message: str
    ) -> None:
        with pytest.raises(ValueError, match=message):
            Masker(**kwargs)  # type: ignore[arg-type]

    def test_invalid_mode_in_a_call_with_pii_present(self) -> None:
        with pytest.raises(ValueError, match="unknown mode"):
            Masker().mask(gen.random_tckn(RNG), mode="shout")

    def test_text_without_pii_is_returned_as_is(self) -> None:
        text = "nothing to see here"
        assert Masker().mask(text) is text

    def test_detect_matches_what_mask_replaces(self) -> None:
        tckn = gen.random_tckn(RNG)
        (span,) = Masker().detect(f"a {tckn} b")
        assert (span.type, span.text) == ("TCKN", tckn)


class TestAllowlist:
    def test_allowlisted_string_is_left_alone_whatever_its_spacing(self) -> None:
        iban = gen.random_iban(RNG)
        m = Masker(allowlist=[gen.group_iban(iban)])
        assert m.mask(f"pay {iban}") == f"pay {iban}"
        assert (
            m.mask(f"pay {gen.group_iban(iban).lower()}") == f"pay {gen.group_iban(iban).lower()}"
        )

    def test_allowlist_only_affects_listed_values(self) -> None:
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        assert Masker(allowlist=[a]).mask(f"{a} {b}") == f"{a} [TCKN]"

    def test_allowlist_regex(self) -> None:
        # e.g. "our own switchboard numbers are public"
        m = Masker(allowlist=[re.compile(r"\+90 212 555 \d\d \d\d")])
        assert (
            m.mask("call +90 212 555 01 02 or +90 532 555 01 02")
            == "call +90 212 555 01 02 or [PHONE]"
        )

    def test_allowlist_beats_a_lower_ranked_overlap(self) -> None:
        email = gen.random_email(RNG)
        assert Masker(allowlist=[email]).mask(email) == email


class TestDenylist:
    def test_literals_are_always_masked_as_custom(self) -> None:
        m = Masker(denylist=["Project Falcon", "Ayşe Yılmaz"])
        assert m.mask("ayşe yılmaz joined Project Falcon") == "[CUSTOM] joined [CUSTOM]"

    def test_longest_term_wins(self) -> None:
        m = Masker(denylist=["Ayşe", "Ayşe Yılmaz"])
        assert m.mask("Ayşe Yılmaz") == "[CUSTOM]"

    def test_word_boundaries(self) -> None:
        assert Masker(denylist=["Ali"]).mask("Alize and Ali.") == "Alize and [CUSTOM]."

    def test_special_characters_are_escaped(self) -> None:
        assert Masker(denylist=["a.b(c)"]).mask("x a.b(c) y axb(c)") == "x [CUSTOM] y axb(c)"

    def test_denylist_works_next_to_builtin_detectors(self) -> None:
        tckn = gen.random_tckn(RNG)
        assert Masker(denylist=["Falcon"]).mask(f"Falcon {tckn}") == "[CUSTOM] [TCKN]"

    def test_denylist_applies_even_when_entities_are_restricted(self) -> None:
        tckn = gen.random_tckn(RNG)
        out = Masker(entities=["EMAIL"], denylist=["Falcon"]).mask(f"Falcon {tckn}")
        assert out == f"[CUSTOM] {tckn}"

    def test_empty_terms_are_ignored(self) -> None:
        assert Masker(denylist=["", ""]).mask("plain") == "plain"

    def test_denylist_tokenizes_too(self) -> None:
        m = Masker(mode="tokenize", denylist=["Falcon"])
        out = m.mask("Falcon, falcon")
        assert out == "<CUSTOM_1>, <CUSTOM_1>"
        assert m.unmask(out) == "Falcon, Falcon"


class TestTokenizeRoundTrip:
    def test_masker_owns_a_vault_and_can_unmask(self) -> None:
        tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
        m = Masker(mode="tokenize")
        masked = m.mask(f"{tckn} wrote from {email}")
        assert masked == "<TCKN_1> wrote from <EMAIL_1>"
        assert m.unmask(masked) == f"{tckn} wrote from {email}"

    def test_shared_vault_gives_consistent_tokens_across_maskers(self) -> None:
        v = TokenVault()
        tckn = gen.random_tckn(RNG)
        assert Masker(mode="tokenize", vault=v).mask(tckn) == Masker(mode="tokenize", vault=v).mask(
            tckn
        )


class TestStreaming:
    def test_mask_lines_is_lazy(self) -> None:
        consumed: list[int] = []

        def source() -> Iterator[str]:
            for i in range(3):
                consumed.append(i)
                yield f"line {i}\n"

        out = Masker().mask_lines(source())
        assert consumed == []  # nothing read yet
        assert next(out) == "line 0\n"
        assert consumed == [0]

    def test_line_endings_are_preserved(self) -> None:
        tckn = gen.random_tckn(RNG)
        lines = [f"{tckn}\n", f"{tckn}\r\n", f"{tckn}"]
        assert list(Masker().mask_lines(lines)) == ["[TCKN]\n", "[TCKN]\r\n", "[TCKN]"]

    def test_mode_override(self) -> None:
        tckn = gen.random_tckn(RNG)
        assert list(Masker().mask_lines([tckn], mode="partial")) == [
            f"{tckn[:2]}*******{tckn[-2:]}"
        ]


def test_module_level_mask_with_options() -> None:
    tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
    assert trmask.mask(f"{tckn} {email}", entities=["TCKN"]) == f"[TCKN] {email}"
    assert trmask.mask(f"{tckn}", mode="partial", min_confidence=0.9) == tckn  # 0.85 < 0.9
