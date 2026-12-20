"""Property-based tests (Hypothesis).

Positive properties: every generated valid identifier is detected, wherever it sits in text.
Negative properties: damaging exactly one digit always makes the checksum fail, so the
damaged number must never be reported as that type.
"""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from tests import generators as gen
from tests import strategies as strat
from trmask import detect


def spans_of(text: str, kind: str) -> list[str]:
    return [s.text for s in detect(text) if s.type == kind]


@given(strat.valid_tckn, strat.filler, strat.filler)
def test_valid_tckn_is_always_detected(tckn: str, pre: str, post: str) -> None:
    assert spans_of(f"{pre} {tckn} {post}", "TCKN") == [tckn]


@given(strat.valid_tckn.flatmap(lambda t: strat.corrupted(t)), strat.filler)
def test_tckn_with_one_wrong_digit_is_never_detected(broken: str, pre: str) -> None:
    assert spans_of(f"{pre} {broken}", "TCKN") == []


@given(strat.valid_vkn, strat.filler, strat.filler)
def test_valid_vkn_with_a_cue_is_always_detected(vkn: str, pre: str, post: str) -> None:
    assert spans_of(f"{pre} vkn {vkn} {post}", "VKN") == [vkn]


@given(
    strat.valid_vkn.filter(lambda v: not gen.looks_like_unix_timestamp(v)),
    strat.filler,
    strat.filler,
)
def test_valid_vkn_is_detected_without_a_cue_unless_it_looks_like_a_timestamp(
    vkn: str, pre: str, post: str
) -> None:
    assert spans_of(f"{pre} {vkn} {post}", "VKN") == [vkn]


@given(strat.valid_vkn.flatmap(lambda t: strat.corrupted(t)), strat.filler)
def test_vkn_with_one_wrong_digit_is_never_detected(broken: str, pre: str) -> None:
    assert spans_of(f"{pre} {broken}", "VKN") == []


@given(strat.valid_iban, st.sampled_from(["compact", "grouped", "lower"]), strat.filler)
def test_valid_iban_is_always_detected(iban: str, style: str, pre: str) -> None:
    written = {
        "compact": iban,
        "grouped": gen.group_iban(iban),
        "lower": gen.group_iban(iban).lower(),
    }[style]
    assert spans_of(f"{pre} {written} .", "IBAN") == [written]


@given(strat.valid_iban.flatmap(lambda t: strat.corrupted(t, skip_first=2)), strat.filler)
def test_iban_with_one_wrong_digit_is_never_detected(broken: str, pre: str) -> None:
    assert spans_of(f"{pre} {broken}", "IBAN") == []
    assert spans_of(f"{pre} {gen.group_iban(broken)}", "IBAN") == []


@given(strat.valid_card, st.sampled_from(["compact", "spaces", "hyphens"]))
def test_valid_card_is_always_detected(number: str, style: str) -> None:
    written = gen.format_card(number, style)
    assert spans_of(f"pan {written} end", "CREDIT_CARD") == [written]


@given(strat.valid_card.flatmap(lambda t: strat.corrupted(t)))
def test_card_with_one_wrong_digit_is_never_detected(broken: str) -> None:
    assert spans_of(f"pan {broken}", "CREDIT_CARD") == []


@given(st.text(max_size=300))
def test_detect_never_crashes_and_spans_are_consistent(text: str) -> None:
    spans = detect(text)
    previous_end = 0
    for s in spans:
        assert 0 <= s.start < s.end <= len(text)
        assert s.start >= previous_end  # sorted, no overlaps
        assert text[s.start : s.end] == s.text
        assert 0.5 <= s.confidence <= 1.0
        previous_end = s.end


@given(st.text(alphabet="0123456789 .-+():@TRtr\n\tabc", max_size=200))
def test_detect_survives_pii_shaped_noise(text: str) -> None:
    for s in detect(text):
        assert text[s.start : s.end] == s.text
