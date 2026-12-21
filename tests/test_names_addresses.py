"""NAME and ADDRESS are opt-in heuristics: test what they catch, what they must leave alone,
and that enabling them never changes the default behaviour."""

from __future__ import annotations

import time

import pytest

import trmask
from trmask import Masker, detect, mask
from trmask.detectors import OPTIONAL_ENTITY_TYPES

BOTH = ["NAME", "ADDRESS"]


def types(text: str, entities: list[str] = BOTH) -> list[tuple[str, str]]:
    return [(s.type, s.text) for s in detect(text, entities=entities)]


class TestOptIn:
    def test_not_in_default_entity_types(self) -> None:
        assert set(OPTIONAL_ENTITY_TYPES) == {"NAME", "ADDRESS"}
        assert not set(OPTIONAL_ENTITY_TYPES) & set(trmask.ENTITY_TYPES)

    def test_default_ignores_names_and_addresses(self) -> None:
        text = "Müşteri: Ayşe Örnek, Örnek Mahallesi Deneme Sokak No:12"
        assert detect(text) == []
        assert mask(text) == text

    def test_unknown_type_error_lists_optional_types(self) -> None:
        with pytest.raises(ValueError, match="NAME"):
            Masker(["NOPE"])


class TestAddress:
    @pytest.mark.parametrize(
        "text",
        [
            "Örnek Mahallesi Deneme Sokak No:12",
            "Örnek Mah. Deneme Sok. No: 12 Daire 3",
            "ÖRNEK MAH. DENEME SOK. NO:5 D:2",
            "Örnek Mah. Deneme Cad. No:7/4",
            "Deneme Bulvarı No:101 Kadıköy/İstanbul",
            "Deneme Caddesi Kapı No 9",
        ],
    )
    def test_full_addresses_are_found(self, text: str) -> None:
        spans = detect("Adres: " + text + " tamam.", entities=["ADDRESS"])
        assert len(spans) == 1
        assert spans[0].confidence >= 0.7

    def test_span_covers_whole_address_but_not_label(self) -> None:
        (span,) = detect("Adres: Örnek Mah. Deneme Sok. No:5 D:2; bitti", entities=["ADDRESS"])
        assert span.text == "Örnek Mah. Deneme Sok. No:5 D:2"

    def test_famous_street_alone_is_not_personal_data(self) -> None:
        assert detect("Deneme Caddesi trafiğe kapatıldı", entities=["ADDRESS"]) == []

    def test_single_component_needs_a_cue(self) -> None:
        # 0.35 on its own is below the threshold ...
        assert detect("Örnek Mah.", entities=["ADDRESS"]) == []
        # ... but the cue word "adres" lifts it over.
        assert detect("Adres Örnek Mah.", entities=["ADDRESS"]) != []

    def test_lowercase_address_is_a_known_limit(self) -> None:
        assert detect("örnek mah. deneme sok. no:5", entities=["ADDRESS"]) == []

    def test_no_marker_words_means_no_scan(self) -> None:
        assert detect("Ayşe Örnek geldi No:5", entities=["ADDRESS"]) == []

    def test_confidence_levels(self) -> None:
        full = detect("Örnek Mah. Deneme Sok. No:5", entities=["ADDRESS"])[0].confidence
        street_no = detect("Deneme Sok. No:5", entities=["ADDRESS"])[0].confidence
        assert full > street_no


class TestName:
    @pytest.mark.parametrize(
        "text",
        ["Ayşe Örnek", "Mehmet Deneme", "AYŞE ÖRNEK", "İBRAHİM DENEME", "Ahmet Can Deneme"],
    )
    def test_known_first_name_plus_surname(self, text: str) -> None:
        assert types(text, ["NAME"]) == [("NAME", text)]

    def test_suffix_after_apostrophe_is_not_swallowed(self) -> None:
        assert types("Mehmet Deneme'nin dosyası", ["NAME"]) == [("NAME", "Mehmet Deneme")]

    @pytest.mark.parametrize(
        "text",
        [
            "Müşteri: Zühtü Bayram",
            "Ad Soyad: Zühtü Bayram",
            "Sayın Zühtü Bayram",
            "Name: Zühtü Bayram",
        ],
    )
    def test_unknown_first_name_needs_a_cue(self, text: str) -> None:
        assert [t for t, _ in types(text, ["NAME"])] == ["NAME"]
        bare = "Zühtü Bayram"
        assert detect(bare, entities=["NAME"]) == []

    def test_label_words_are_not_part_of_the_name(self) -> None:
        (span,) = detect("Sayın Ayşe Örnek,", entities=["NAME"])
        assert span.text == "Ayşe Örnek"

    def test_ambiguous_first_names_do_not_fire_on_their_own(self) -> None:
        for text in ("Deniz Bank", "Can Holding", "Umut Sokağı", "Gül Pasta"):
            assert detect(text, entities=["NAME"]) == [], text

    def test_ordinary_capitalised_text_is_left_alone(self) -> None:
        text = "Connection Reset By Peer. Internal Server Error. Yeni Sipariş Alındı"
        assert detect(text, entities=["NAME"]) == []

    def test_known_false_positive_is_documented(self) -> None:
        # A brand that starts with a common given name: this is the price of the heuristic.
        # The allowlist is the escape hatch.
        assert detect("Ali Express", entities=["NAME"])
        m = Masker(["NAME"], allowlist=["Ali Express"])
        assert m.mask("Ali Express") == "Ali Express"


class TestTogether:
    def test_mixed_line(self) -> None:
        text = "Müşteri: Ayşe Örnek, Örnek Mahallesi Deneme Sokak No:12 Daire 3 Kadıköy/İstanbul"
        assert mask(text, entities=BOTH) == "Müşteri: [NAME], [ADDRESS]"

    def test_combined_with_default_types(self) -> None:
        masker = Masker(list(trmask.ENTITY_TYPES) + BOTH)
        out = masker.mask("Ayşe Örnek 0532 123 45 67 ayse@example.com")
        assert out == "[NAME] [PHONE] [EMAIL]"

    def test_partial_mode_keeps_shape(self) -> None:
        assert mask("Ayşe Örnek", entities=["NAME"], mode="partial") == "Ay** ***ek"

    def test_tokenize_is_case_insensitive(self) -> None:
        m = Masker(["NAME"], mode="tokenize")
        out = m.mask("Ayşe Örnek ... AYŞE ÖRNEK ... Mehmet Deneme")
        assert out == "<NAME_1> ... <NAME_1> ... <NAME_2>"  # same person -> same token
        assert m.unmask("<NAME_2>") == "Mehmet Deneme"

    def test_entities_string_is_accepted(self) -> None:
        assert mask("Ayşe Örnek", entities="NAME") == "[NAME]"


class TestPerformanceAndSafety:
    def test_pathological_input_is_linear(self) -> None:
        # Long runs of capitalised words / marker words must not blow up (no ReDoS).
        hostile = "Aaa " * 20_000 + "Mah. " * 5_000 + "A" * 50_000
        start = time.perf_counter()
        detect(hostile, entities=BOTH)
        assert time.perf_counter() - start < 5.0

    def test_default_scanner_unchanged_by_optional_detectors(self) -> None:
        text = "TC 10000000146 tel 0532 123 45 67"
        assert detect(text) == detect(text, entities=list(trmask.ENTITY_TYPES))
