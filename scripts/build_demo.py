"""Build the demo repo locally: `uv run python scripts/build_demo.py <dest> [B01 B02 ...]`."""

import sys
from pathlib import Path

from repofix.demo import build_demo

if __name__ == "__main__":
    dest = Path(sys.argv[1])
    bugs = sys.argv[2:] or None
    print(build_demo(dest, bugs))
