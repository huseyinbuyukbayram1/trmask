"""Things that LOOK like personal data but must NOT be reported.

This is the reason checksums exist, so these tests are the heart of the project. Every
"invalid on purpose" number is first confirmed invalid by the independent oracle in
``tests.generators`` so a lucky checksum can never make a test pass for the wrong reason.
"""

from __future__ import annotations

import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests import generators as gen
from trmask import detect

RNG = random.Random(99)


def types_of(text: str) -> set[str]:
    return {s.type for s in detect(text)}


def invalid_numbers(n: int, length: int, oracle: object, *, nonzero: bool = False) -> list[str]:
    rng = random.Random(length * 1000 + n)
    out: list[str] = []
    while len(out) < n:
        value = gen.digits(rng, length, first_nonzero=nonzero)
        if not oracle(value):  # type: ignore[operator]
            out.append(value)
    return out


class TestElevenDigitNumbers:
    @pytest.mark.parametrize("value", invalid_numbers(40, 11, gen.oracle_tckn, nonzero=True))
    def test_random_eleven_digit_numbers_are_not_tckn(self, value: str) -> None:
        assert "TCKN" not in types_of(f"kimlik no {value}")  # even WITH a cue word

    def test_single_wrong_digit_in_a_real_looking_tckn(self) -> None:
        valid = gen.random_tckn(RNG)
        for i in range(11):
            for d in "0123456789":
                if d != valid[i]:
                    broken = gen.change_digit(valid, i, d)
                    assert "TCKN" not in types_of(f"tckn: {broken}")

    def test_all_zero_and_repeated_digits(self) -> None:
        for d in "0123456789":
            assert "TCKN" not in types_of(d * 11)

    def test_famous_sequential_number_fails_the_checksum(self) -> None:
        assert gen.oracle_tckn("12345678901") is False
        assert "TCKN" not in types_of("12345678901")


class TestOrderNumbersAndIds:
    @pytest.mark.parametrize(
        "text",
        [
            "ORD-2024-000123456",
            "order_id=20240501123456",
            "SIP-20240501-123456",
            "invoice 2024/05/000123",
            "ref: 9988776655443322",  # 16 digits, fails Luhn
            "tracking 1Z999AA10123456784",
            "sku 100200300",
            "uuid 550e8400-e29b-41d4-a716-446655440000",
            "build #12345",
        ],
    )
    def test_ids_are_left_alone(self, text: str) -> None:
        assert gen.oracle_luhn("9988776655443322") is False  # guard for the 16-digit example
        assert detect(text) == []

    def test_long_digit_runs_that_contain_valid_numbers_inside(self) -> None:
        # A valid TCKN glued into a longer number is part of an identifier, not a TCKN.
        tckn = gen.random_tckn(RNG)
        assert "TCKN" not in types_of(f"id{tckn}99")
        assert "TCKN" not in types_of(f"{tckn}{tckn}")


class TestTimestampsAndNumbers:
    @pytest.mark.parametrize(
        "text",
        [
            "2024-05-01T12:34:56.789Z",
            "2024-05-01 12:34:56,789",
            "12:30:45",
            "1714564496",  # unix seconds
            "1714564496123",  # unix milliseconds (13 digits, leading 1)
            "1714564496123456",  # microseconds (16 digits, leading 1)
            "3.14159265358979",
            "1,234,567.89",
            "version 1.2.3",
            "v10.0.19045",
            "01.05.2024 14:30",
            "took 12345678901 ns",
        ],
    )
    def test_timestamps_and_numbers_are_left_alone(self, text: str) -> None:
        # Guards for the examples whose digits could by chance be valid:
        assert not gen.oracle_vkn("1714564496")
        assert not gen.oracle_tckn("12345678901")
        assert detect(text) == []


class TestUnixTimestamps:
    """10-digit epoch seconds pass the VKN checksum 1 time in 10; they are the #1 log decoy."""

    def test_valid_vkn_shaped_timestamps_are_not_reported_without_context(self) -> None:
        rng = random.Random(1)
        checked = 0
        while checked < 50:
            candidate = gen.vkn_from_first9(str(rng.randint(140_000_000, 199_999_999)))
            assert gen.looks_like_unix_timestamp(candidate)
            assert gen.oracle_vkn(candidate)  # checksum-valid on purpose
            assert detect(f"ts={candidate}") == []
            assert detect(f"epoch {candidate} done") == []
            checked += 1

    def test_a_cue_word_still_finds_a_vkn_in_the_timestamp_range(self) -> None:
        vkn = gen.vkn_from_first9("171456449")
        assert [s.type for s in detect(f"VKN: {vkn}")] == ["VKN"]
        assert [s.type for s in detect(f"x {vkn}", min_confidence=0.4)] == ["VKN"]

    def test_numbers_just_outside_the_timestamp_range_are_reported(self) -> None:
        for first9 in ("139999999", "200000000", "500000000"):
            vkn = gen.vkn_from_first9(first9)
            assert [s.type for s in detect(f"x {vkn}")] == ["VKN"]


class TestOtherLookalikes:
    @pytest.mark.parametrize(
        "text",
        [
            "std::vector<int>",
            "namespace a::b",
            "aa:bb:cc:dd:ee:ff",
            "size 10 MB 100",
            "file.tar.gz",
            "user@",
            "@handle",
            "100% done",
            "Merhaba, ben Ali. Bugün 5 elma aldım.",
        ],
    )
    def test_lookalikes(self, text: str) -> None:
        assert detect(text) == []

    def test_ten_digit_numbers_failing_the_vkn_check(self) -> None:
        for value in invalid_numbers(40, 10, gen.oracle_vkn):
            assert "VKN" not in types_of(f"vergi no {value}")

    def test_sixteen_digit_numbers_failing_luhn(self) -> None:
        rng = random.Random(5)
        checked = 0
        while checked < 40:
            value = gen.digits(rng, 16, first_nonzero=True)
            if not gen.oracle_luhn(value):
                assert "CREDIT_CARD" not in types_of(f"kart {value}")
                checked += 1


@given(st.text(alphabet="0123456789", min_size=11, max_size=11).filter(lambda s: s[0] != "0"))
def test_property_eleven_digits_are_tckn_iff_oracle_says_so(value: str) -> None:
    found = any(s.type == "TCKN" for s in detect(f"x {value} y"))
    assert found is gen.oracle_tckn(value)


@given(st.text(alphabet="0123456789", min_size=10, max_size=10))
def test_property_bare_ten_digits_are_vkn_iff_valid_and_not_a_timestamp(value: str) -> None:
    found = any(s.type == "VKN" for s in detect(f"x {value} y"))
    assert found is (gen.oracle_vkn(value) and not gen.looks_like_unix_timestamp(value))


@given(st.text(alphabet="0123456789", min_size=10, max_size=10))
def test_property_with_a_cue_every_valid_vkn_is_found_timestamp_or_not(value: str) -> None:
    found = any(s.type == "VKN" for s in detect(f"vergi no {value} y"))
    assert found is gen.oracle_vkn(value)
