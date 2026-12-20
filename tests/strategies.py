"""Hypothesis strategies built on top of ``tests.generators``."""

from __future__ import annotations

from hypothesis import strategies as st

from tests import generators as gen

_digit = st.sampled_from("0123456789")
_nonzero_digit = st.sampled_from("123456789")


def _digit_string(n: int) -> st.SearchStrategy[str]:
    return st.text(alphabet="0123456789", min_size=n, max_size=n)


valid_tckn = st.builds(
    lambda a, rest: gen.tckn_from_first9(a + rest), _nonzero_digit, _digit_string(8)
)
valid_vkn = st.builds(gen.vkn_from_first9, _digit_string(9))
valid_iban = st.builds(gen.iban_from_parts, _digit_string(5), _digit_string(16))
valid_card = st.one_of(
    st.builds(lambda r: gen.luhn_complete("4" + r), _digit_string(14)),
    st.builds(lambda r: gen.luhn_complete("53" + r), _digit_string(13)),
    st.builds(lambda r: gen.luhn_complete("37" + r), _digit_string(12)),
    st.builds(lambda r: gen.luhn_complete("9792" + r), _digit_string(11)),
)

# Filler text that cannot accidentally contain or touch digits, '@', ':' or cue words.
filler = st.text(alphabet="abdfghjklmnpqrsuvwxyz ", max_size=12)


@st.composite
def corrupted(draw: st.DrawFn, value: str, *, skip_first: int = 0) -> str:
    """``value`` with exactly one digit replaced by a different digit."""
    positions = [i for i, c in enumerate(value) if c.isdigit() and i >= skip_first]
    index = draw(st.sampled_from(positions))
    new = draw(st.sampled_from([d for d in "0123456789" if d != value[index]]))
    return gen.change_digit(value, index, new)
