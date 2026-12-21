"""Command line interface: ``trmask [FILE ...] --mode partial``.

Streams line by line, so a multi-gigabyte log needs only a few kilobytes of memory.
Reads standard input when no file (or ``-``) is given and writes to standard output unless
``-o`` is used, so it drops into pipes: ``kubectl logs pod | trmask | less``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import BinaryIO

from . import __version__
from .core import Masker
from .detectors import ENTITY_TYPES, OPTIONAL_ENTITY_TYPES
from .masking import MODES, TokenVault


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="trmask",
        description="Mask Turkish personal data (TCKN, VKN, IBAN, cards, phones, ...) in text.",
        epilog="Reads stdin when no FILE is given. Not legal advice; see the README.",
    )
    p.add_argument("files", nargs="*", metavar="FILE", help="input files ('-' = stdin)")
    p.add_argument("-m", "--mode", choices=MODES, default="redact", help="default: redact")
    p.add_argument(
        "-e",
        "--entities",
        metavar="TYPES",
        help=(
            f"comma-separated types to mask (default: {', '.join(ENTITY_TYPES)}). "
            f"Opt-in heuristic types: {', '.join(OPTIONAL_ENTITY_TYPES)}"
        ),
    )
    p.add_argument("-o", "--output", metavar="FILE", help="write here instead of stdout")
    p.add_argument(
        "--min-confidence", type=float, default=0.5, metavar="X", help="threshold 0-1 (default 0.5)"
    )
    p.add_argument("--no-context", action="store_true", help="ignore cue words like 'TC', 'IBAN'")
    p.add_argument(
        "--allow", action="append", default=[], metavar="VALUE", help="never mask this value"
    )
    p.add_argument(
        "--deny", action="append", default=[], metavar="TEXT", help="always mask this text"
    )
    p.add_argument(
        "--map",
        metavar="FILE",
        help="token map (JSON) for tokenize/--unmask. WARNING: it contains the real values",
    )
    p.add_argument("--unmask", action="store_true", help="restore tokens using --map")
    p.add_argument(
        "--json",
        action="store_true",
        help="treat each line as a JSON document (JSON Lines); lines that are not JSON are "
        "masked as plain text. Output is re-serialised (spacing may change)",
    )
    p.add_argument(
        "--secret-key",
        action="append",
        default=[],
        metavar="NAME",
        help="with --json: always mask the value of this field (repeatable), e.g. password",
    )
    p.add_argument("--stats", action="store_true", help="print match counts to stderr")
    p.add_argument("--version", action="version", version=f"trmask {__version__}")
    return p


def _lines(path: str) -> Iterator[str]:
    """Yield decoded lines, byte-exact: undecodable bytes survive via surrogateescape."""
    if path == "-":
        source: Iterable[bytes] = getattr(sys.stdin, "buffer", None) or _TextAsBytes(sys.stdin)
        for raw in source:
            yield raw.decode("utf-8", "surrogateescape")
    else:
        with open(path, "rb") as fh:
            for raw in fh:
                yield raw.decode("utf-8", "surrogateescape")


class _TextAsBytes:
    """Adapter for stdin objects without ``.buffer`` (some test harnesses, odd embeddings)."""

    def __init__(self, text_stream: object) -> None:
        self._it = iter(text_stream)  # type: ignore[call-overload]

    def __iter__(self) -> Iterator[bytes]:
        for line in self._it:
            yield str(line).encode("utf-8", "surrogateescape")


def _json_line(masker: Masker, line: str, counts: Counter[str]) -> str:
    """Mask one JSON Lines record; anything that is not valid JSON is masked as plain text.

    Never dropping or failing on a bad line matters: a log scrubber that crashes on one
    malformed record would leave the rest of the file unmasked.
    """
    body = line.rstrip("\r\n")
    eol = line[len(body) :]
    if body.strip():
        try:
            doc = json.loads(body)
        except ValueError:
            pass
        else:
            return json.dumps(masker.mask_json(doc, counts=counts), ensure_ascii=False) + eol
    spans = masker.detect(line)
    counts.update(s.type for s in spans)
    return masker.mask_spans(line, spans)


def _open_out(path: str | None) -> BinaryIO:
    if path:
        return open(path, "wb")  # closed in _run()
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:  # pragma: no cover - only for stdout objects without a byte layer
        raise OSError("stdout has no binary buffer")
    return buffer  # type: ignore[no-any-return]


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.unmask and not args.map:
        parser.error("--unmask needs --map FILE")
    if not 0.0 <= args.min_confidence <= 1.0:
        parser.error("--min-confidence must be between 0 and 1")
    if args.secret_key and not args.json:
        parser.error("--secret-key needs --json")
    if args.json and args.unmask:
        parser.error("--json and --unmask cannot be combined")

    entities = [e.strip() for e in args.entities.split(",") if e.strip()] if args.entities else None
    inputs = args.files or ["-"]

    try:
        return _run(args, entities, inputs)
    except BrokenPipeError:
        # e.g. `trmask big.log | head`: the reader left early, which is normal. Point stdout at
        # /dev/null so the interpreter's exit-time flush does not print a second traceback.
        with contextlib.suppress(OSError, ValueError, AttributeError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (OSError, ValueError) as exc:
        print(f"trmask: error: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace, entities: list[str] | None, inputs: list[str]) -> int:
    vault = TokenVault()
    map_path = Path(args.map) if args.map else None
    if map_path is not None and (args.unmask or map_path.exists()):
        vault = TokenVault.load(map_path)  # --unmask needs it; tokenize reuses old numbering

    allow = [re.compile(re.escape(a)) for a in args.allow]  # plain text, matched as a whole
    masker = Masker(
        entities,
        args.mode,
        min_confidence=args.min_confidence,
        context=not args.no_context,
        allowlist=allow,
        denylist=args.deny,
        vault=vault,
        secret_keys=args.secret_key,
    )

    if args.mode == "tokenize" and not args.unmask and map_path is None:
        print(
            "trmask: note: tokenize without --map: the tokens cannot be reversed later",
            file=sys.stderr,
        )

    counts: Counter[str] = Counter()
    out = _open_out(args.output)
    try:
        for path in inputs:
            for line in _lines(path):
                if args.unmask:
                    result = vault.unmask(line)
                elif args.json:
                    result = _json_line(masker, line, counts)
                elif args.stats:
                    spans = masker.detect(line)
                    counts.update(s.type for s in spans)
                    result = masker.mask_spans(line, spans)
                else:
                    result = masker.mask(line)
                out.write(result.encode("utf-8", "surrogateescape"))
        out.flush()
    finally:
        if args.output:
            out.close()

    if map_path is not None and args.mode == "tokenize" and not args.unmask:
        vault.save(map_path)
    if args.stats:
        total = sum(counts.values())
        detail = ", ".join(f"{n} {t}" for t, n in sorted(counts.items())) or "nothing found"
        print(f"trmask: {detail} ({total} total)", file=sys.stderr)
    return 0
