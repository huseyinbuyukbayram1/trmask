from __future__ import annotations

import random

import pytest

from tests import generators as gen
from trmask import _checksums as ck


class TestTckn:
    def test_generated_numbers_validate(self) -> None:
        rng = random.Random(1)
        for _ in range(500):
            assert ck.tckn_is_valid(gen.random_tckn(rng))

    def test_agrees_with_independent_oracle_on_random_numbers(self) -> None:
        # 11-digit random numbers are valid only ~1% of the time, so 20k draws exercise both
        # outcomes; the oracle uses the "7*odd + 9*even" formulation.
        rng = random.Random(2)
        hits = 0
        for _ in range(20_000):
            value = gen.digits(rng, 11, first_nonzero=True)
            expected = gen.oracle_tckn(value)
            hits += expected
            assert ck.tckn_is_valid(value) is expected
        assert hits > 0  # make sure the positive branch was really covered

    def test_hand_computed_example(self) -> None:
        # first nine digits 123456789: odd = 1+3+5+7+9 = 25, even = 2+4+6+8 = 20
        # d10 = (7*25 - 20) mod 10 = 155 mod 10 = 5 ; d11 = (45 + 5) mod 10 = 0
        assert ck.tckn_is_valid("12345678950")
        assert not ck.tckn_is_valid("12345678951")  # wrong 11th digit
        assert not ck.tckn_is_valid("12345678901")  # wrong 10th digit

    def test_first_digit_zero_is_rejected_even_if_checksums_match(self) -> None:
        # 012345678 + computed check digits would pass the arithmetic but not the rule.
        d = "012345678"
        odd = sum(int(d[i]) for i in (0, 2, 4, 6, 8))
        even = sum(int(d[i]) for i in (1, 3, 5, 7))
        d10 = (7 * odd - even) % 10
        d11 = (sum(int(c) for c in d) + d10) % 10
        assert not ck.tckn_is_valid(f"{d}{d10}{d11}")

    @pytest.mark.parametrize(
        "value", ["", "1234567890", "123456789012", "1234567890a", "١٢٣٤٥٦٧٨٩٥٠", "²2345678950"]
    )
    def test_malformed_input(self, value: str) -> None:
        assert not ck.tckn_is_valid(value)


class TestVkn:
    def test_generated_numbers_validate(self) -> None:
        rng = random.Random(3)
        for _ in range(500):
            assert ck.vkn_is_valid(gen.random_vkn(rng))

    def test_agrees_with_independent_oracle_on_random_numbers(self) -> None:
        rng = random.Random(4)
        hits = 0
        for _ in range(20_000):
            value = gen.digits(rng, 10)
            expected = gen.oracle_vkn(value)
            hits += expected
            assert ck.vkn_is_valid(value) is expected
        assert hits > 1000  # roughly one in ten random numbers is valid

    def test_hand_computed_example(self) -> None:
        # Worked by hand in docs/HOW_IT_WORKS.md. First nine digits 314159265:
        #   per-digit contributions 7, 9, 2, 7, 0, 3, 4, 5, 3  ->  sum 40
        #   check digit = (10 - 40 mod 10) mod 10 = 0
        # The second digit shows the special case: tmp = 9 gives 9*256 mod 9 = 0, which the
        # rule bumps to 9.
        assert ck.vkn_is_valid("3141592650")
        assert not ck.vkn_is_valid("3141592651")

    def test_leading_zero_is_allowed(self) -> None:
        assert ck.vkn_is_valid(gen.vkn_from_first9("012345678"))

    @pytest.mark.parametrize("value", ["", "123456789", "12345678901", "12345678a0", "١٢٣٤٥٦٧٨٩٠"])
    def test_malformed_input(self, value: str) -> None:
        assert not ck.vkn_is_valid(value)


class TestIban:
    def test_generated_turkish_ibans_validate(self) -> None:
        rng = random.Random(5)
        for _ in range(500):
            iban = gen.random_iban(rng)
            assert len(iban) == 26
            assert ck.tr_iban_is_valid(iban)
            assert ck.tr_iban_is_valid(gen.group_iban(iban))
            assert ck.tr_iban_is_valid(iban.lower())

    def test_generic_mod97_against_published_example(self) -> None:
        # The example IBAN from the Wikipedia article (a documentation sample, not a real account).
        assert ck.iban_mod97_is_valid("GB82 WEST 1234 5698 7654 32")
        assert not ck.iban_mod97_is_valid("GB82 WEST 1234 5698 7654 33")

    def test_rejects_wrong_country_length_or_characters(self) -> None:
        good = gen.iban_from_parts("00000", "0000000000000001")
        assert ck.tr_iban_is_valid(good)
        assert not ck.tr_iban_is_valid(good[:-1])  # 25 chars
        assert not ck.tr_iban_is_valid("DE" + good[2:])  # wrong country
        assert not ck.tr_iban_is_valid(good[:-1] + "A")  # letter in the digits part
        assert not ck.iban_mod97_is_valid("TR3")  # too short
        assert not ck.iban_mod97_is_valid("TR33-0006-1005")  # punctuation

    def test_every_single_digit_error_is_caught(self) -> None:
        # ISO 7064 MOD 97-10 detects all single-digit substitutions. Check exhaustively.
        iban = gen.iban_from_parts("12345", "6789012345678901")
        for i in range(2, 26):
            for new in "0123456789":
                if new != iban[i]:
                    assert not ck.tr_iban_is_valid(gen.change_digit(iban, i, new))


class TestLuhn:
    def test_published_example(self) -> None:
        assert ck.luhn_is_valid("79927398713")  # the example from the Wikipedia article
        assert not ck.luhn_is_valid("79927398710")

    def test_agrees_with_oracle(self) -> None:
        rng = random.Random(6)
        for _ in range(5000):
            value = gen.digits(rng, 16)
            assert ck.luhn_is_valid(value) is gen.oracle_luhn(value)

    def test_empty_and_non_digit_input(self) -> None:
        assert not ck.luhn_is_valid("")
        assert not ck.luhn_is_valid("4111 1111")


class TestCardPlausible:
    def test_generated_cards_of_every_scheme(self) -> None:
        rng = random.Random(7)
        for scheme in ("visa", "mastercard", "amex", "troy"):
            for _ in range(100):
                assert ck.card_is_plausible(gen.random_card(rng, scheme))

    def test_rejects_repeated_digit_runs_even_though_luhn_passes(self) -> None:
        assert ck.luhn_is_valid("0000000000000000")
        assert not ck.card_is_plausible("0000000000000000")

    def test_rejects_bad_length_and_unknown_leading_digit(self) -> None:
        assert not ck.card_is_plausible(gen.luhn_complete("4" + "1" * 10))  # 12 digits
        assert not ck.card_is_plausible(gen.luhn_complete("1" + "2" * 14))  # leading 1
        assert not ck.card_is_plausible(gen.luhn_complete("9" + "1" * 14))  # 9 but not 9792
