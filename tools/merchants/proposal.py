"""The quarterly proposal of the merchant list (spec 0134, AC-18).

    python -m merchants.proposal [--day YYYY-MM-DD]      (run from tools/)

Fetches the public sources (the one network step), builds the draft and the list and writes
``proposals/merchants/merchants.csv``, ``merchants.toml`` and ``CHANGES.md``. It never touches
``merchants/``; the workflow *accept merchants* moves the proposal there.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import build, draft, fetch, fetch_more


def names_of(path: Path) -> dict[str, str]:
    """id to name of a list file; an empty mapping when it does not exist."""
    if not path.is_file():
        return {}
    rows = csv.DictReader(path.read_text("utf-8").splitlines())
    return {row["id"]: row["name"] for row in rows}


def changes_text(old: dict[str, str], new: dict[str, str]) -> str:
    """CHANGES.md: the counts and the names added and removed."""
    added = sorted(name for key, name in new.items() if key not in old)
    removed = sorted(name for key, name in old.items() if key not in new)
    lines = [
        "# Merchant list proposal",
        "",
        f"- rows now: {len(old)}",
        f"- rows in the proposal: {len(new)}",
        f"- added: {len(added)}",
        f"- removed: {len(removed)}",
        "",
        "## Added",
        "",
        *(f"- {name}" for name in added),
        "",
        "## Removed",
        "",
        *(f"- {name}" for name in removed),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", default=datetime.now(UTC).date().isoformat())
    args = parser.parse_args(argv)
    for step in (fetch.main, fetch_more.main, draft.main):
        if step([]) != 0:
            return 1
    if build.main(["--day", args.day]) != 0:
        return 1
    out = build.PROPOSAL
    (out / "CHANGES.md").write_text(
        changes_text(names_of(build.LIST), names_of(out / "merchants.csv")), "utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
