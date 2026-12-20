"""The README's Python examples must really run and print what the README says.

Convention: inside a ```python block, a comment line starting with ``# =>`` is the expected
output. The expected lines of a block must equal the lines it prints, in order.
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path

import pytest

README = Path(__file__).resolve().parent.parent / "README.md"
BLOCKS = re.findall(r"```python\n(.*?)```", README.read_text(encoding="utf-8"), flags=re.S)


def test_the_readme_has_python_examples() -> None:
    assert len(BLOCKS) >= 4


@pytest.mark.parametrize("code", BLOCKS, ids=[f"block{i}" for i in range(len(BLOCKS))])
def test_readme_example_runs_and_prints_the_documented_output(code: str) -> None:
    expected = [line.split("# =>", 1)[1].strip() for line in code.splitlines() if "# =>" in line]
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        exec(compile(code, "<README>", "exec"), {"__name__": "__readme__"})
    actual = [line.strip() for line in stdout.getvalue().splitlines()]
    assert actual == expected
