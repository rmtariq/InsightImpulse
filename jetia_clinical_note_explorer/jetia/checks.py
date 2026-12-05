"""Run the built-in integrity checks."""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    tests = Path(__file__).resolve().parents[1] / "tests"
    import pytest

    return pytest.main(["-q", str(tests)])


if __name__ == "__main__":
    sys.exit(main())
