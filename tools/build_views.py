"""Builds the six built files of the folder (spec 0134, AC-12, AC-21).

python tools/build_views.py [--root PATH]
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import sharedlists


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=sharedlists.default_root())
    parser.add_argument("--today", default=None, help="accepted for symmetry, unused")
    args = parser.parse_args(argv)
    for rel in sharedlists.build_all_views(args.root):
        print(f"wrote {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
