"""Checks every list of the folder (spec 0134, AC-6).

    python tools/check_lists.py [--root PATH] [--today YYYY-MM-DD] [--freshness]

One line ``<path>:<line>: <code>`` per finding; exit 1 on a finding, else 0.
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import sharedlists


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=sharedlists.default_root())
    parser.add_argument("--today", type=date.fromisoformat, default=None)
    parser.add_argument("--freshness", action="store_true")
    args = parser.parse_args(argv)
    today = args.today or sharedlists.utc_today()
    if args.freshness:
        findings = sharedlists.freshness(args.root, today)
    else:
        findings = sharedlists.check_all(args.root, today)
    for finding in findings:
        print(finding.render())
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
