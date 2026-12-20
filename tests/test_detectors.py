from __future__ import annotations

import random
from itertools import pairwise

import pytest

import trmask
from tests import generators as gen
from trmask import Span, detect
from trmask.detectors import CONTEXT_BOOST, DEFAULT_MIN_CONFIDENCE, Scanner, normalize_entities

RNG = random.Random(42)


def types_of(text: str, **kwargs: object) -> list[str]:
    return [s.type for s in detect(text, **kwargs)]  # type: ignore[arg-type]


def only(text: str, expected_type: str) -> Span:
    spans = detect(text)
    assert [s.type for s in spans] == [expected_type], spans
    return spans[0]


class TestSpanContract:
    def test_offsets_point_at_the_matched_text(self) -> None:
        tckn = gen.random_tckn(RNG)
        text = f"before {tckn} after"
        (span,) = detect(text)
        assert text[span.start : span.end] == span.text == tckn
        assert (span.start, span.end) == (7, 18)

    def test_spans_are_sorted_and_do_not_overlap(self) -> None:
        text = f"{gen.random_email(RNG)} {gen.random_tckn(RNG)} {gen.random_ipv4(RNG)}"
        spans = detect(text)
        assert len(spans) == 3
        assert all(a.end <= b.start for a, b in pairwise(spans))

    def test_empty_and_pii_free_text(self) -> None:
        assert detect("") == []
        assert detect("Merhaba dünya, bugün hava çok güzel.") == []

    def test_span_is_immutable(self) -> None:
        span = Span(0, 1, "TCKN", 0.9, "x")
        with pytest.raises(AttributeError):
            span.start = 5  # type: ignore[misc]


class TestTckn:
    def test_valid_tckn_is_found_without_any_context(self) -> None:
        tckn = gen.random_tckn(RNG)
        span = only(f"value {tckn} end", "TCKN")
        assert span.confidence == pytest.approx(0.85)

    def test_context_raises_confidence(self) -> None:
        tckn = gen.random_tckn(RNG)
        with_cue = only(f"T.C. Kimlik No: {tckn}", "TCKN")
        assert with_cue.confidence == pytest.approx(min(1.0, 0.85 + CONTEXT_BOOST))

    @pytest.mark.parametrize(
        "cue", ["KİMLİK NO", "kimlik numarası", "TCKN", "TC", "T.C.", "Vatandaşlık"]
    )
    def test_turkish_cue_words_in_any_casing(self, cue: str) -> None:
        tckn = gen.random_tckn(RNG)
        assert only(f"{cue}: {tckn}", "TCKN").confidence > 0.85

    def test_cue_after_the_number_also_counts(self) -> None:
        tckn = gen.random_tckn(RNG)
        assert only(f"{tckn} (TC)", "TCKN").confidence > 0.85

    def test_context_can_be_disabled(self) -> None:
        tckn = gen.random_tckn(RNG)
        (span,) = detect(f"TC: {tckn}", context=False)
        assert span.confidence == pytest.approx(0.85)

    @pytest.mark.parametrize("template", ["({})", "[{}]", "id={}", "{},", "{}.", '"{}"', "x:{}\n"])
    def test_punctuation_around_the_number(self, template: str) -> None:
        tckn = gen.random_tckn(RNG)
        (span,) = detect(template.format(tckn))
        assert span.text == tckn

    def test_not_part_of_a_longer_digit_run_or_decimal(self) -> None:
        tckn = gen.random_tckn(RNG)
        assert detect(f"{tckn}7") == []
        assert detect(f"7{tckn}") == []
        assert detect(f"3.{tckn}") == []
        assert detect(f"{tckn}.5") == []


class TestVkn:
    def test_valid_vkn_without_context_is_just_above_the_default_threshold(self) -> None:
        vkn = gen.vkn_from_first9("314159265")
        span = only(f"x {vkn} y", "VKN")
        assert DEFAULT_MIN_CONFIDENCE <= span.confidence < 0.6

    def test_cue_makes_vkn_confident(self) -> None:
        vkn = gen.vkn_from_first9("314159265")
        assert only(f"Vergi No: {vkn}", "VKN").confidence == pytest.approx(0.85)

    def test_raising_the_threshold_requires_context_for_vkn(self) -> None:
        vkn = gen.vkn_from_first9("314159265")
        assert detect(f"x {vkn} y", min_confidence=0.6) == []
        assert [s.type for s in detect(f"VKN {vkn}", min_confidence=0.6)] == ["VKN"]

    def test_leading_zero_vkn(self) -> None:
        vkn = gen.vkn_from_first9("012345678")
        assert only(f"vkn {vkn}", "VKN").text == vkn


class TestIban:
    def test_compact_grouped_and_lowercase(self) -> None:
        iban = gen.random_iban(RNG)
        for form in (iban, gen.group_iban(iban), iban.lower(), gen.group_iban(iban).lower()):
            assert only(f"IBAN: {form} ok", "IBAN").text == form

    def test_wrong_check_digits_are_ignored(self) -> None:
        iban = gen.random_iban(RNG)
        broken = iban[:2] + f"{(int(iban[2:4]) + 1) % 100:02d}" + iban[4:]
        assert "IBAN" not in types_of(broken)

    def test_does_not_start_inside_a_longer_alphanumeric_token(self) -> None:
        assert detect("X" + gen.random_iban(RNG)) == []


class TestCreditCard:
    @pytest.mark.parametrize("style", ["compact", "spaces", "hyphens"])
    @pytest.mark.parametrize("scheme", ["visa", "mastercard", "amex", "troy"])
    def test_formats_and_schemes(self, scheme: str, style: str) -> None:
        number = gen.format_card(gen.random_card(RNG, scheme), style)
        assert only(f"pan {number}.", "CREDIT_CARD").text == number

    def test_luhn_failure_is_ignored(self) -> None:
        valid = gen.random_card(RNG, "visa")
        invalid = gen.change_digit(valid, 5, "0" if valid[5] != "0" else "1")
        assert "CREDIT_CARD" not in types_of(invalid)


class TestPhone:
    @pytest.mark.parametrize(
        "template",
        [
            "+90 532 123 45 67",
            "+905321234567",
            "0090 532 123 45 67",
            "0532 123 45 67",
            "05321234567",
            "0 (532) 123 45 67",
            "0532-123-45-67",
            "(0532) 123 45 67",
            "532 123 45 67",
            "+90 (212) 123 45 67",
            "0212 123 45 67",
            "02121234567",
            "+90.532.123.45.67",
        ],
    )
    def test_supported_formats(self, template: str) -> None:
        assert only(f"Tel: {template}", "PHONE").text == template.rstrip(".")

    def test_bare_ten_digit_number_needs_context(self) -> None:
        # Ten bare digits are far too common (order numbers, ...) to call a phone number alone.
        number = "5321234567"
        assert "PHONE" not in types_of(f"order {number}")
        assert only(f"Cep: {number}", "PHONE").confidence >= 0.65

    def test_international_prefix_needs_no_context(self) -> None:
        assert only("call +90 532 123 45 67", "PHONE").confidence == pytest.approx(0.9)

    def test_ten_digit_vkn_wins_over_ambiguous_bare_phone_without_context(self) -> None:
        number = gen.vkn_from_first9("532123456")
        assert types_of(f"x {number} y") == ["VKN"]

    def test_context_lets_phone_win_the_ambiguity(self) -> None:
        number = gen.vkn_from_first9("532123456")
        assert types_of(f"Telefon: {number}") == ["PHONE"]

    def test_wrong_area_digit_is_not_a_phone(self) -> None:
        assert "PHONE" not in types_of("+90 132 123 45 67")


class TestPlate:
    @pytest.mark.parametrize(
        "plate", ["34 ABC 123", "06 AB 1234", "81 A 1234", "01 ZY 99", "34ABC123"]
    )
    def test_valid_plates(self, plate: str) -> None:
        spans = detect(f"plaka {plate}")
        assert [s.type for s in spans] == ["PLATE"]
        assert spans[0].text == plate

    @pytest.mark.parametrize("plate", ["00 ABC 123", "82 ABC 123", "99 AB 123", "34 ABCD 123"])
    def test_invalid_province_or_letter_group(self, plate: str) -> None:
        assert "PLATE" not in types_of(plate)

    def test_excluded_letters_and_lowercase(self) -> None:
        assert "PLATE" not in types_of("34 QWX 123")
        assert "PLATE" not in types_of("34 abc 123")

    def test_unit_like_letter_groups_are_not_plates_without_context(self) -> None:
        assert detect("size 10 MB 100 and 81 KB 1024") == []

    def test_unit_like_letter_groups_are_plates_when_a_cue_says_so(self) -> None:
        # "34 KM 123" is a legitimate series; only context can tell it from "34 KM 123 road".
        assert [s.type for s in detect("plaka 34 KM 123")] == ["PLATE"]
        assert [s.type for s in detect("plate 06 MB 4567")] == ["PLATE"]

    def test_plate_alone_is_borderline_but_found(self) -> None:
        span = only("park 34 ABC 123", "PLATE")
        assert span.confidence == pytest.approx(0.55)
        assert only("araç plakası 34 ABC 123", "PLATE").confidence > 0.8


class TestEmail:
    @pytest.mark.parametrize(
        "email",
        ["ali.veli@example.com", "a+tag@mail.example.org", "x_y-z@sub.domain.example.co.uk"],
    )
    def test_valid_emails(self, email: str) -> None:
        assert only(f"mail {email}.", "EMAIL").text == email

    @pytest.mark.parametrize("bad", ["a..b@example.com", "@example.com", "a@b", "a@-x.com"])
    def test_invalid_emails(self, bad: str) -> None:
        assert "EMAIL" not in types_of(bad)

    def test_email_wins_over_a_phone_like_local_part(self) -> None:
        span = only("05321234567@sms.example.com", "EMAIL")
        assert span.text == "05321234567@sms.example.com"


class TestIp:
    def test_ipv4(self) -> None:
        assert only("from 192.0.2.17:8080", "IPV4").text == "192.0.2.17"

    @pytest.mark.parametrize(
        "bad", ["256.1.1.1", "1.2.3", "01.02.03.04", "1.2.3.4.5", "12.10.2024"]
    )
    def test_not_ipv4(self, bad: str) -> None:
        assert "IPV4" not in types_of(bad)

    @pytest.mark.parametrize(
        "addr",
        [
            "2001:db8::1",
            "2001:0db8:0000:0000:0000:0000:0000:0001",
            "fe80::1ff:fe23:4567:890a",
            "::ffff",
        ],
    )
    def test_ipv6(self, addr: str) -> None:
        assert only(f"client {addr} connected", "IPV6").text == addr

    @pytest.mark.parametrize(
        "bad",
        [
            "12:30:45",
            "std::vector",
            "a::b",
            "::",
            "::1",
            "aa:bb:cc:dd:ee:ff",
            "1:2:3:4:5:6:7:8:9",
            "g::1",
        ],
    )
    def test_not_ipv6(self, bad: str) -> None:
        assert "IPV6" not in types_of(bad)


class TestEntityFilter:
    def test_restrict_to_some_types(self) -> None:
        text = f"{gen.random_tckn(RNG)} {gen.random_email(RNG)}"
        assert types_of(text, entities=["EMAIL"]) == ["EMAIL"]
        assert types_of(text, entities={"tckn"}) == ["TCKN"]
        assert types_of(text, entities="TCKN") == ["TCKN"]

    def test_unknown_entity_is_a_clear_error(self) -> None:
        with pytest.raises(ValueError, match=r"unknown entity type.*NOPE"):
            detect("x", entities=["NOPE"])

    def test_normalize_entities(self) -> None:
        assert normalize_entities(None) is None
        assert normalize_entities(["tckn", "Iban"]) == frozenset({"TCKN", "IBAN"})

    def test_entity_types_are_exported(self) -> None:
        assert {
            "TCKN",
            "VKN",
            "IBAN",
            "CREDIT_CARD",
            "PHONE",
            "PLATE",
            "EMAIL",
            "IPV4",
            "IPV6",
        } == set(trmask.ENTITY_TYPES)


class TestMixedLine:
    def test_realistic_log_line(self) -> None:
        tckn, iban = gen.random_tckn(RNG), gen.group_iban(gen.random_iban(RNG))
        line = (
            f"2024-05-01T12:30:45.123Z INFO user=ali@example.org tckn={tckn} "
            f"ip=203.0.113.9 iban={iban} order=ORD-20240501-000123"
        )
        assert types_of(line) == ["EMAIL", "TCKN", "IPV4", "IBAN"]


class TestScannerEdgeCases:
    def test_scanner_with_no_detectors_finds_nothing(self) -> None:
        assert Scanner([]).scan("12345678901") == []

    def test_allow_callback_skips_a_span(self) -> None:
        tckn = gen.random_tckn(RNG)
        scanner = trmask.detectors.get_scanner(None)
        assert scanner.scan(tckn, allow=lambda t: t == tckn) == []
