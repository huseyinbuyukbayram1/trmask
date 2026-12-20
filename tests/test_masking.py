from __future__ import annotations

import json
import os
import random
import re
from pathlib import Path

import pytest

import trmask
from tests import generators as gen
from trmask.masking import TokenVault, build_replacer, canonical_key, partial, redact

RNG = random.Random(7)


class TestRedact:
    def test_redact_names_the_type(self) -> None:
        assert redact("TCKN") == "[TCKN]"

    def test_module_level_redact_is_the_default_mode(self) -> None:
        tckn = gen.random_tckn(RNG)
        assert trmask.mask(f"TC: {tckn}!") == "TC: [TCKN]!"


class TestPartial:
    def test_documented_example_shape(self) -> None:
        assert partial("12345678950") == "12*******50"

    def test_separators_are_preserved(self) -> None:
        assert partial("TR33 0006 1005") == "TR** **** **05"
        assert partial("ali@example.com") == "al*@*******.*om"

    def test_short_values_are_fully_masked(self) -> None:
        assert partial("1234") == "****"
        assert partial("12345") == "12*45"
        assert partial("ab") == "**"

    def test_keep_parameter(self) -> None:
        assert partial("12345678950", keep=0) == "***********"
        assert partial("12345678950", keep=3) == "123*****950"

    def test_turkish_letters_count_as_characters(self) -> None:
        assert partial("ÇAĞRI ŞÜKRÜ") == "ÇA*** ***RÜ"
        assert partial("şükrü") == "şü*rü"

    def test_end_to_end(self) -> None:
        tckn = gen.random_tckn(RNG)
        out = trmask.mask(f"TC: {tckn}", mode="partial")
        assert out == f"TC: {tckn[:2]}{'*' * 7}{tckn[-2:]}"


class TestTokenVault:
    def test_numbering_is_per_type_and_stable(self) -> None:
        v = TokenVault()
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        assert v.token_for("TCKN", a) == "<TCKN_1>"
        assert v.token_for("TCKN", b) == "<TCKN_2>"
        assert v.token_for("TCKN", a) == "<TCKN_1>"  # same value, same token
        assert v.token_for("EMAIL", "x@example.com") == "<EMAIL_1>"
        assert len(v) == 3

    def test_same_value_written_differently_gets_the_same_token(self) -> None:
        v = TokenVault()
        iban = gen.random_iban(RNG)
        assert v.token_for("IBAN", iban) == v.token_for("IBAN", gen.group_iban(iban).lower())
        assert v.token_for("PHONE", "0532 123 45 67") == v.token_for("PHONE", "+90 (532) 123 45 67")
        assert v.token_for("EMAIL", "Ali@Example.com") == v.token_for("EMAIL", "ali@example.com")
        assert v.token_for("PLATE", "34 ABC 123") == v.token_for("PLATE", "34ABC123")

    def test_unmask_restores_first_seen_spelling(self) -> None:
        v = TokenVault()
        iban = gen.random_iban(RNG)
        grouped = gen.group_iban(iban)
        token = v.token_for("IBAN", grouped)
        v.token_for("IBAN", iban)
        assert v.unmask(f"Hesap {token} onaylandı") == f"Hesap {grouped} onaylandı"

    def test_unknown_tokens_and_plain_text_are_untouched(self) -> None:
        v = TokenVault()
        assert v.unmask("<TCKN_9> and <html> and 1 < 2") == "<TCKN_9> and <html> and 1 < 2"
        assert v.unmask("no brackets") == "no brackets"
        assert v.lookup("<TCKN_1>") is None

    def test_clear(self) -> None:
        v = TokenVault()
        v.token_for("TCKN", gen.random_tckn(RNG))
        v.clear()
        assert len(v) == 0
        assert v.token_for("TCKN", gen.random_tckn(RNG)) == "<TCKN_1>"

    def test_ipv6_is_canonicalised(self) -> None:
        assert canonical_key("IPV6", "2001:0db8:0:0:0:0:0:1") == canonical_key(
            "IPV6", "2001:db8::1"
        )

    def test_tokenize_mode_end_to_end(self) -> None:
        v = TokenVault()
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        text = f"TC {a}; again {a}; other {b}"
        out = trmask.mask(text, mode="tokenize", vault=v)
        assert out == "TC <TCKN_1>; again <TCKN_1>; other <TCKN_2>"
        assert v.unmask(out) == text

    def test_tokenize_without_vault_still_returns_tokens(self) -> None:
        assert trmask.mask(f"TC {gen.random_tckn(RNG)}", mode="tokenize") == "TC <TCKN_1>"


class TestVaultPersistence:
    def test_save_load_roundtrip_and_numbering_continues(self, tmp_path: Path) -> None:
        v = TokenVault()
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        v.token_for("TCKN", a)
        v.token_for("EMAIL", "x@example.com")
        path = tmp_path / "map.json"
        v.save(path)

        loaded = TokenVault.load(path)
        assert loaded.unmask("<TCKN_1> <EMAIL_1>") == f"{a} x@example.com"
        assert loaded.token_for("TCKN", a) == "<TCKN_1>"  # existing value keeps its token
        assert loaded.token_for("TCKN", b) == "<TCKN_2>"  # new value continues the count

    @pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
    def test_saved_file_is_private(self, tmp_path: Path) -> None:
        path = tmp_path / "map.json"
        TokenVault().save(path)
        assert (path.stat().st_mode & 0o777) == 0o600

    @pytest.mark.parametrize(
        "content",
        [
            '{"version": 2, "tokens": {}}',
            '{"version": 1, "tokens": []}',
            '{"version": 1, "tokens": {"not-a-token": "x"}}',
            '{"version": 1, "tokens": {"<TCKN_1>": 5}}',
        ],
    )
    def test_load_rejects_malformed_files(self, tmp_path: Path, content: str) -> None:
        path = tmp_path / "bad.json"
        path.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError, match=r"token map|invalid entry"):
            TokenVault.load(path)

    def test_load_rejects_non_json(self, tmp_path: Path) -> None:
        path = tmp_path / "bad.json"
        path.write_text("nope", encoding="utf-8")
        with pytest.raises(json.JSONDecodeError):
            TokenVault.load(path)

    def test_file_content_is_plain_json_with_the_original_values(self, tmp_path: Path) -> None:
        # Documented behaviour: the map holds real data, which is why it is opt-in only.
        v = TokenVault()
        v.token_for("EMAIL", "ğ@example.com")
        path = tmp_path / "map.json"
        v.save(path)
        assert json.loads(path.read_text(encoding="utf-8"))["tokens"] == {
            "<EMAIL_1>": "ğ@example.com"
        }


def test_build_replacer_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="unknown mode 'shout'"):
        build_replacer("shout", TokenVault(), 2)


def test_token_regex_matches_multi_word_types() -> None:
    v = TokenVault()
    token = v.token_for("CREDIT_CARD", gen.random_card(RNG, "visa"))
    assert token == "<CREDIT_CARD_1>"
    assert re.fullmatch(r"<([A-Z][A-Z0-9_]*)_(\d+)>", token)
