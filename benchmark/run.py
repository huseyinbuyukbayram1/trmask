"""Generate a synthetic log and measure trmask's throughput on it.

    python benchmark/run.py                  # 1,000,000 lines (what the README reports)
    python benchmark/run.py --lines 100000   # quick run

Everything is synthetic: the personal data comes from ``tests/generators.py`` (valid
checksums, reserved documentation IP ranges, example.* e-mail domains). About 10% of the
lines carry one or two items; the rest are ordinary log lines, deliberately salted with
look-alikes (order numbers, epoch timestamps, 11-digit counters) that must NOT be masked.

The file is written once to ``benchmark/data/`` (git-ignored) and streamed line by line, so
the measurement includes the I/O cost a real log scrubber would pay.
"""

from __future__ import annotations

import argparse
import os
import platform
import random
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import generators as gen  # noqa: E402

from trmask import Masker, __version__  # noqa: E402

DATA_DIR = ROOT / "benchmark" / "data"
PII_RATE = 0.10  # share of lines that contain personal data

SERVICES = ["auth", "payments", "orders", "gateway", "notifier", "search", "billing"]
LEVELS = ["INFO", "INFO", "INFO", "DEBUG", "WARN", "ERROR"]
MESSAGES = [
    "request completed status=200 latency_ms={n}",
    "cache miss key=session:{n} ttl=300",
    "retrying upstream call attempt=2 backoff_ms={n}",
    "order created order_id=ORD-{d12} items={n}",
    "job finished queue=default duration_ms={n} counter={d11}",
    "heartbeat ok node=n{n} epoch={epoch}",
    "connection pool size={n} idle={n}",
]


def generate(path: Path, lines: int, seed: int = 2024) -> tuple[int, bytearray]:
    rng = random.Random(seed)
    # Pre-build pools: computing a valid IBAN per line would benchmark the generator instead.
    pools: dict[str, list[str]] = {
        "tckn": [gen.random_tckn(rng) for _ in range(2000)],
        "iban": [gen.group_iban(gen.random_iban(rng)) for _ in range(2000)],
        "card": [gen.format_card(gen.random_card(rng), "spaces") for _ in range(2000)],
        "phone": [gen.random_phone(rng) for _ in range(2000)],
        "email": [gen.random_email(rng) for _ in range(2000)],
        "ip": [gen.random_ipv4(rng) for _ in range(2000)],
        "plate": [gen.random_plate(rng) for _ in range(2000)],
    }
    templates = [
        "user={email} tckn={tckn}",
        "login from ip={ip} user={email}",
        "payout to iban={iban} owner_tc={tckn}",
        "card={card} charged",
        "sms sent to tel {phone}",
        "vehicle plaka {plate} registered",
        "contact {email} {phone}",
    ]
    written = 0
    has_pii = bytearray(lines)  # ground truth: 1 where we planted personal data
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for i in range(lines):
            day, hour, minute = 1 + i % 28, i % 24, i % 60
            ts = f"2024-05-{day:02d}T{hour:02d}:{minute:02d}:{(i * 7) % 60:02d}.{i % 1000:03d}Z"
            body = rng.choice(MESSAGES).format(
                n=rng.randint(1, 99999),
                d11=rng.randint(10**10, 10**11 - 1),
                d12=rng.randint(10**11, 10**12 - 1),
                epoch=1_700_000_000 + i,
            )
            if rng.random() < PII_RATE:
                has_pii[i] = 1
                tpl = rng.choice(templates)
                body += " " + tpl.format(**{k: rng.choice(v) for k, v in pools.items()})
            line = f"{ts} {rng.choice(LEVELS)} {rng.choice(SERVICES)} {body}\n"
            fh.write(line)
            written += len(line.encode("utf-8"))
    return written, has_pii


def timed(label: str, fn: Callable[[], int], size_bytes: int, lines: int) -> tuple[str, float]:
    start = time.perf_counter()
    hits = fn()
    elapsed = time.perf_counter() - start
    print(
        f"| {label:<22} | {elapsed:8.2f} | {lines / elapsed:12,.0f} "
        f"| {size_bytes / elapsed / 1e6:8.1f} | {hits:>9,} |",
        flush=True,
    )
    return label, elapsed


def cpu_name() -> str:
    if sys.platform == "darwin":
        out = subprocess.run(
            ["sysctl", "-n", "machdep.cpu.brand_string"],
            capture_output=True,
            text=True,
            check=False,
        )
        if out.stdout.strip():
            return out.stdout.strip()
    return platform.processor() or platform.machine()


def report_quality(path: Path, has_pii: bytearray) -> None:
    """Line-level accuracy against the planted ground truth (not timed)."""
    masker = Masker()
    planted = caught = spurious = 0
    examples: list[str] = []
    with path.open("r", encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            spans = masker.detect(line)
            if has_pii[i]:
                planted += 1
                caught += bool(spans)
            elif spans:
                spurious += 1
                if len(examples) < 5:
                    examples.append(f"{spans[0].type}={spans[0].text!r}")
    clean = len(has_pii) - planted
    print(
        f"\nquality (line level): planted {planted:,} | caught {caught:,} "
        f"({caught / planted:.2%}) | spurious on {clean:,} clean lines: {spurious:,} "
        f"({spurious / clean:.3%})"
    )
    if examples:
        print("  first spurious matches:", ", ".join(examples))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--lines", type=int, default=1_000_000)
    ap.add_argument("--keep", action="store_true", help="keep the generated log file")
    args = ap.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / f"synthetic_{args.lines}.log"
    t0 = time.perf_counter()
    size, has_pii = generate(path, args.lines)
    print(f"generated {args.lines:,} lines, {size / 1e6:.1f} MB in {time.perf_counter() - t0:.1f}s")
    print(
        f"machine: {cpu_name()} | {platform.system()} {platform.release()} | "
        f"Python {platform.python_version()} | trmask {__version__} | cores: {os.cpu_count()}\n"
    )

    def read_only() -> int:
        with path.open("r", encoding="utf-8") as fh:
            return sum(1 for _ in fh)

    def run_detect() -> int:
        masker = Masker()
        with path.open("r", encoding="utf-8") as fh:
            return sum(len(masker.detect(line)) for line in fh)

    def run_mask(mode: str) -> Callable[[], int]:
        def inner() -> int:
            masker = Masker(mode=mode)
            changed = 0
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    changed += masker.mask(line) != line
            return changed

        return inner

    print("| step                   | seconds  |  lines/sec   |   MB/s   | lines hit |")
    print("|------------------------|----------|--------------|----------|-----------|")
    timed("read only (baseline)", read_only, size, args.lines)
    timed("detect", run_detect, size, args.lines)
    for mode in ("redact", "partial", "tokenize"):
        timed(f"mask ({mode})", run_mask(mode), size, args.lines)

    report_quality(path, has_pii)
    if not args.keep:
        path.unlink()


if __name__ == "__main__":
    main()
