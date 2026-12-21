"""Structured-log support: Masker.mask_json and the CLI's --json mode."""

from __future__ import annotations

import io
import json
import random
from pathlib import Path

import pytest

from tests import generators as gen
from trmask import Masker
from trmask.cli import main

TCKN = gen.random_tckn(random.Random(1))


def run_cli(monkeypatch: pytest.MonkeyPatch, args: list[str], stdin: str) -> tuple[int, str]:
    class _In:
        buffer = io.BytesIO(stdin.encode("utf-8"))

    class _Out:
        buffer = io.BytesIO()

    monkeypatch.setattr("sys.stdin", _In)
    monkeypatch.setattr("sys.stdout", _Out)
    code = main(args)
    return code, _Out.buffer.getvalue().decode("utf-8")


class TestMaskJson:
    def test_walks_nested_structures(self) -> None:
        doc = {"a": {"b": [f"tc {TCKN}", {"c": "mail ali@example.com"}]}, "n": 1}
        out = Masker().mask_json(doc)
        assert out == {"a": {"b": ["tc [TCKN]", {"c": "mail [EMAIL]"}]}, "n": 1}

    def test_input_is_not_modified(self) -> None:
        doc = {"tc": TCKN}
        Masker().mask_json(doc)
        assert doc == {"tc": TCKN}

    def test_keys_are_left_alone(self) -> None:
        assert Masker().mask_json({TCKN: "x"}) == {TCKN: "x"}

    def test_numbers_checked_but_kept_when_clean(self) -> None:
        out = Masker().mask_json({"tc": int(TCKN), "order": 12345678901, "pi": 3.14, "ok": True})
        assert out == {"tc": "[TCKN]", "order": 12345678901, "pi": 3.14, "ok": True}
        assert isinstance(out["order"], int)

    def test_none_bool_float_untouched(self) -> None:
        assert Masker().mask_json([None, True, 1.5]) == [None, True, 1.5]

    def test_unknown_types_pass_through(self) -> None:
        blob = b"bytes are not JSON"
        assert Masker().mask_json({"x": blob}) == {"x": blob}

    def test_tuples_stay_tuples(self) -> None:
        assert Masker().mask_json((f"tc {TCKN}",)) == ("tc [TCKN]",)

    def test_key_acts_as_cue_word(self) -> None:
        # a bare 10-digit run is not convincing alone (0.35) ...
        assert Masker().mask_json({"note": "5321234567"}) == {"note": "5321234567"}
        # ... but under a "phone" key it is
        assert Masker().mask_json({"phone": "5321234567"}) == {"phone": "[PHONE]"}
        assert Masker(context=False).mask_json({"phone": "5321234567"}) == {"phone": "5321234567"}

    def test_list_items_inherit_the_key(self) -> None:
        assert Masker().mask_json({"phones": ["5321234567"]}) == {"phones": ["[PHONE]"]}

    def test_escaped_text_still_found(self) -> None:
        raw = '{"name": "Ay\\u015fe \\u00d6rnek"}'  # \u escapes: invisible to a text scan
        out = Masker(["NAME"]).mask_json(json.loads(raw))
        assert out == {"name": "[NAME]"}

    def test_modes_and_tokens(self) -> None:
        m = Masker(mode="tokenize")
        out = m.mask_json({"a": f"tc {TCKN}", "b": f"TC: {TCKN}"})
        assert out == {"a": "tc <TCKN_1>", "b": "TC: <TCKN_1>"}
        assert m.unmask(out["a"]) == f"tc {TCKN}"
        assert Masker().mask_json({"tc": TCKN}, "partial") == {
            "tc": f"{TCKN[:2]}*******{TCKN[-2:]}"
        }

    def test_bad_mode_fails_early(self) -> None:
        with pytest.raises(ValueError, match="unknown mode"):
            Masker().mask_json({}, "nope")

    def test_counts(self) -> None:
        counts: dict[str, int] = {}
        Masker().mask_json({"a": TCKN, "b": [TCKN, "x@example.com"]}, counts=counts)
        assert counts == {"TCKN": 2, "EMAIL": 1}

    def test_empty_string_is_fine(self) -> None:
        assert Masker().mask_json({"a": ""}) == {"a": ""}


class TestSecretKeys:
    def test_secret_value_masked_whatever_it_is(self) -> None:
        m = Masker(secret_keys=["password", "api_key"])
        out = m.mask_json({"password": "hunter2", "apiKey": "k-123", "user": "ali"})
        assert out == {"password": "[SECRET]", "apiKey": "[SECRET]", "user": "ali"}

    def test_partial_never_shows_secret_characters(self) -> None:
        m = Masker(secret_keys=["password"])
        assert m.mask_json({"password": "hunter2"}, "partial") == {"password": "[SECRET]"}

    def test_nested_values_under_a_secret_key_are_all_masked(self) -> None:
        m = Masker(secret_keys=["credentials"])
        out = m.mask_json({"credentials": {"user": "ali", "pass": ["a", 5]}})
        assert out == {"credentials": {"user": "[SECRET]", "pass": ["[SECRET]", "[SECRET]"]}}

    def test_custom_type_via_mapping(self) -> None:
        m = Masker(secret_keys={"token": "AUTH"})
        assert m.mask_json({"Token": "abc"}) == {"Token": "[AUTH]"}

    def test_none_and_bool_stay_under_secret_key(self) -> None:
        m = Masker(secret_keys=["password"])
        assert m.mask_json({"password": None}) == {"password": None}

    def test_counted(self) -> None:
        counts: dict[str, int] = {}
        Masker(secret_keys=["pw"]).mask_json({"pw": "x"}, counts=counts)
        assert counts == {"SECRET": 1}


class TestCliJson:
    def test_jsonl(self, monkeypatch: pytest.MonkeyPatch) -> None:
        lines = [{"tc": TCKN, "msg": "hi"}, {"phone": "5321234567", "password": "x"}]
        stdin = "".join(json.dumps(d) + "\n" for d in lines)
        code, out = run_cli(monkeypatch, ["--json", "--secret-key", "password"], stdin)
        assert code == 0
        got = [json.loads(line) for line in out.splitlines()]
        assert got == [
            {"tc": "[TCKN]", "msg": "hi"},
            {"phone": "[PHONE]", "password": "[SECRET]"},
        ]

    def test_non_json_line_falls_back_to_text(self, monkeypatch: pytest.MonkeyPatch) -> None:
        stdin = f'plain line tc {TCKN}\n{{"broken": \n\n{{"ok": "{TCKN}"}}\r\n'
        code, out = run_cli(monkeypatch, ["--json"], stdin)
        assert code == 0
        assert out.split("\n")[0] == "plain line tc [TCKN]"
        assert out.split("\n")[1] == '{"broken": '  # unchanged, not dropped
        assert out.endswith('{"ok":"[TCKN]"}\r\n'.replace('":"', '": "'))

    def test_non_ascii_is_not_escaped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _, out = run_cli(monkeypatch, ["--json"], '{"m": "Müşteri çıktı"}\n')
        assert "Müşteri çıktı" in out

    def test_stats(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        run_cli(monkeypatch, ["--json", "--stats"], f'{{"a": "{TCKN}"}}\n')
        assert "TCKN" in capsys.readouterr().err

    def test_secret_key_requires_json(self) -> None:
        with pytest.raises(SystemExit):
            main(["--secret-key", "password"])

    def test_json_and_unmask_conflict(self, tmp_path: Path) -> None:
        with pytest.raises(SystemExit):
            main(["--json", "--unmask", "--map", str(tmp_path / "m.json")])


from hypothesis import given  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from tests.strategies import valid_tckn  # noqa: E402


def _leaves(node: object) -> list[object]:
    if isinstance(node, dict):
        return [x for v in node.values() for x in _leaves(v)]
    if isinstance(node, list):
        return [x for v in node for x in _leaves(v)]
    return [node]


_json_docs = st.recursive(
    valid_tckn.map(lambda t: f"tc {t}") | st.text(max_size=8),
    lambda kids: (
        st.lists(kids, max_size=3) | st.dictionaries(st.text(max_size=5), kids, max_size=3)
    ),
    max_leaves=8,
)


@given(_json_docs)
def test_every_leaf_that_held_pii_is_changed_in_any_json_shape(doc: object) -> None:
    """Whatever the nesting, a leaf the plain detector flags must come out different.

    (The key is only ever an extra cue, which can raise a confidence but never lower it, so
    "flagged without the key" implies "masked with the key".)
    """
    out = Masker().mask_json(doc)
    for before, after in zip(_leaves(doc), _leaves(out), strict=True):
        if isinstance(before, str) and Masker().detect(before):
            assert after != before
