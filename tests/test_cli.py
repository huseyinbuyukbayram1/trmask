from __future__ import annotations

import io
import random
import subprocess
import sys
from pathlib import Path

import pytest

from tests import generators as gen
from trmask import __version__
from trmask.cli import main

RNG = random.Random(31)


def feed_stdin(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data), encoding="utf-8"))


def run(capsys: pytest.CaptureFixture[str], *argv: str, expect: int = 0) -> tuple[str, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    assert code == expect, captured.err
    return captured.out, captured.err


class TestFilesAndStreams:
    def test_file_to_stdout(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        tckn = gen.random_tckn(RNG)
        log = tmp_path / "app.log"
        log.write_text(f"ok line\nTC: {tckn}\n", encoding="utf-8")
        out, _ = run(capsys, str(log), "--mode", "partial")
        assert out == f"ok line\nTC: {tckn[:2]}*******{tckn[-2:]}\n"

    def test_stdin_to_stdout_is_the_default(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        feed_stdin(monkeypatch, f"TC {gen.random_tckn(RNG)}\n".encode())
        out, _ = run(capsys)
        assert out == "TC [TCKN]\n"

    def test_dash_means_stdin_and_files_are_concatenated(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a = tmp_path / "a.log"
        a.write_text("first\n", encoding="utf-8")
        feed_stdin(monkeypatch, b"from stdin\n")
        out, _ = run(capsys, str(a), "-")
        assert out == "first\nfrom stdin\n"

    def test_output_file(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        src, dst = tmp_path / "in.log", tmp_path / "out.log"
        src.write_text(f"{gen.random_email(RNG)}\n", encoding="utf-8")
        out, _ = run(capsys, str(src), "-o", str(dst))
        assert out == ""
        assert dst.read_text(encoding="utf-8") == "[EMAIL]\n"

    def test_bytes_that_are_not_utf8_and_crlf_survive_untouched(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        src, dst = tmp_path / "in.log", tmp_path / "out.log"
        src.write_bytes(b"caf\xe9 \xff\r\nTC " + gen.random_tckn(RNG).encode() + b"\r\nlast")
        run(capsys, str(src), "-o", str(dst))
        assert dst.read_bytes() == b"caf\xe9 \xff\r\nTC [TCKN]\r\nlast"

    def test_unicode_text(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        src = tmp_path / "in.log"
        src.write_text(f"Şükrü Çağrı: {gen.random_email(RNG)}\n", encoding="utf-8")
        out, _ = run(capsys, str(src))
        assert out == "Şükrü Çağrı: [EMAIL]\n"

    def test_missing_file_is_a_clean_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        _, err = run(capsys, "/nonexistent/file.log", expect=1)
        assert err.startswith("trmask: error:")
        assert "Traceback" not in err


class TestOptions:
    def test_entities_filter(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        tckn, email = gen.random_tckn(RNG), gen.random_email(RNG)
        feed_stdin(monkeypatch, f"{tckn} {email}\n".encode())
        out, _ = run(capsys, "-e", "email, ipv4")
        assert out == f"{tckn} [EMAIL]\n"

    def test_unknown_entity_reports_an_error(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        feed_stdin(monkeypatch, b"x\n")
        _, err = run(capsys, "-e", "NOPE", expect=1)
        assert "unknown entity type" in err

    def test_allow_and_deny(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        feed_stdin(monkeypatch, f"{a} {b} Falcon\n".encode())
        out, _ = run(capsys, "--allow", a, "--deny", "Falcon")
        assert out == f"{a} [TCKN] [CUSTOM]\n"

    def test_min_confidence_and_no_context(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        vkn = gen.vkn_from_first9("314159265")
        feed_stdin(monkeypatch, f"x {vkn}\nVKN {vkn}\n".encode())
        out, _ = run(capsys, "--min-confidence", "0.6")
        assert out == f"x {vkn}\nVKN [VKN]\n"
        feed_stdin(monkeypatch, f"VKN {vkn}\n".encode())
        out, _ = run(capsys, "--min-confidence", "0.6", "--no-context")
        assert out == f"VKN {vkn}\n"

    def test_min_confidence_out_of_range(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["--min-confidence", "2"])
        assert exc.value.code == 2
        assert "between 0 and 1" in capsys.readouterr().err

    def test_stats_go_to_stderr(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        feed_stdin(
            monkeypatch,
            f"{gen.random_tckn(RNG)} {gen.random_tckn(RNG)} {gen.random_email(RNG)}\n".encode(),
        )
        out, err = run(capsys, "--stats")
        assert out == "[TCKN] [TCKN] [EMAIL]\n"
        assert err.strip() == "trmask: 1 EMAIL, 2 TCKN (3 total)"

    def test_stats_when_nothing_is_found(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        feed_stdin(monkeypatch, b"nothing\n")
        _, err = run(capsys, "--stats")
        assert "nothing found (0 total)" in err

    def test_version(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["--version"])
        assert exc.value.code == 0
        assert capsys.readouterr().out.strip() == f"trmask {__version__}"


class TestTokenizeAndUnmask:
    def test_roundtrip_through_a_map_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        tckn = gen.random_tckn(RNG)
        token_map = tmp_path / "map.json"

        feed_stdin(monkeypatch, f"TC {tckn} and again {tckn}\n".encode())
        masked, err = run(capsys, "--mode", "tokenize", "--map", str(token_map))
        assert masked == "TC <TCKN_1> and again <TCKN_1>\n"
        assert "cannot be reversed" not in err  # a map was given, so no warning

        feed_stdin(monkeypatch, b"model says: <TCKN_1> is fine\n")
        restored, _ = run(capsys, "--unmask", "--map", str(token_map))
        assert restored == f"model says: {tckn} is fine\n"

    def test_existing_map_keeps_numbering_across_runs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a, b = gen.random_tckn(RNG), gen.random_tckn(RNG)
        token_map = tmp_path / "map.json"
        feed_stdin(monkeypatch, f"{a}\n".encode())
        run(capsys, "-m", "tokenize", "--map", str(token_map))
        feed_stdin(monkeypatch, f"{b} {a}\n".encode())
        out, _ = run(capsys, "-m", "tokenize", "--map", str(token_map))
        assert out == "<TCKN_2> <TCKN_1>\n"

    def test_tokenize_without_a_map_warns(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        feed_stdin(monkeypatch, f"{gen.random_tckn(RNG)}\n".encode())
        out, err = run(capsys, "-m", "tokenize")
        assert out == "<TCKN_1>\n"
        assert "cannot be reversed" in err

    def test_unmask_requires_a_map(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc:
            main(["--unmask"])
        assert exc.value.code == 2
        assert "--unmask needs --map" in capsys.readouterr().err

    def test_unmask_with_a_missing_map_is_a_clean_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        feed_stdin(monkeypatch, b"<TCKN_1>\n")
        _, err = run(capsys, "--unmask", "--map", str(tmp_path / "nope.json"), expect=1)
        assert err.startswith("trmask: error:")


class TestRealProcess:
    """Spawn the real console entry point once to prove packaging and pipes work."""

    def test_python_dash_m_with_a_pipe(self) -> None:
        tckn = gen.random_tckn(RNG)
        proc = subprocess.run(
            [sys.executable, "-m", "trmask", "--mode", "redact"],
            input=f"TC: {tckn}\n".encode(),
            capture_output=True,
            check=True,
        )
        assert proc.stdout == b"TC: [TCKN]\n"
        assert proc.stderr == b""

    def test_closed_pipe_is_not_an_error(self, tmp_path: Path) -> None:
        # `trmask big.log | head -1` closes the pipe early; that must not produce a traceback.
        big = tmp_path / "big.log"
        big.write_text("line\n" * 200_000, encoding="utf-8")
        proc = subprocess.run(
            f"{sys.executable} -m trmask {big} | head -n 1",
            shell=True,
            capture_output=True,
            check=False,
        )
        assert proc.stdout == b"line\n"
        assert b"Traceback" not in proc.stderr


class TestEdgeCases:
    def test_stdin_without_a_binary_layer(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Some embeddings replace sys.stdin with an object that has no .buffer.
        monkeypatch.setattr(sys, "stdin", io.StringIO(f"TC {gen.random_tckn(RNG)}\n"))
        out, _ = run(capsys)
        assert out == "TC [TCKN]\n"

    def test_broken_pipe_exits_quietly(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        def boom(*_: object) -> int:
            raise BrokenPipeError

        monkeypatch.setattr("trmask.cli._run", boom)
        # Redirecting fd 1 to /dev/null is only meaningful for a real stdout, which pytest's
        # capture replaces; the handler tolerates that, so the exit code is what we check.
        assert main(["x"]) == 0
        assert capsys.readouterr().err == ""
