"""Writes manifest.toml after every check passed (spec 0134, AC-7; spec 0162, AC-18).

python tools/build_manifest.py [--root PATH] [--today YYYY-MM-DD] [--repository OWNER/NAME]
                               [--first]

In the public folder (the one that holds list_keys.toml) the manifest is format 2: it names the
repository (--repository, else GITHUB_REPOSITORY, else exit 1 ``repository_unknown``), its
``sequence`` is raised when the lists changed, and ``issued`` is the UTC time of that change. A
missing manifest is refused (exit 1 ``manifest_missing``) unless --first writes sequence 1;
--first with a manifest that exists exits 1 ``manifest_exists`` and writes nothing. The private
folder keeps format 1.
"""

import argparse
import os
import sys
import tomllib
from collections.abc import Sequence
from datetime import date
from pathlib import Path

import sharedlists


def _refuse(code: str) -> int:
    print(code)
    return 1


def _has_sequence(text: str) -> bool:
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    return type(document.get("sequence")) is int and isinstance(
        document.get("issued"), str
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=sharedlists.default_root())
    parser.add_argument("--today", type=date.fromisoformat, default=None)
    parser.add_argument("--repository", default=None)
    parser.add_argument("--first", action="store_true")
    args = parser.parse_args(argv)
    today = args.today or sharedlists.utc_today()
    path = args.root / "manifest.toml"
    public = sharedlists.is_public(args.root)
    repository = args.repository or os.environ.get("GITHUB_REPOSITORY") or None
    if public:
        if repository is None:
            return _refuse("repository_unknown")
        if args.first and path.is_file():
            return _refuse("manifest_exists")
        if not args.first and not path.is_file():
            return _refuse("manifest_missing")
        if not args.first and not _has_sequence(path.read_text("utf-8")):
            # a sequence is never restarted: stop and write nothing
            return _refuse("manifest_unreadable")
    findings = sharedlists.check_all(args.root, today, with_manifest=False)
    if findings:
        for finding in findings:
            print(finding.render())
        return 1
    old = path.read_text("utf-8") if path.is_file() else None
    if public:
        text = sharedlists.build_manifest_text(
            args.root, today, old, repository=repository, first=args.first
        )
    else:
        text = sharedlists.build_manifest_text(args.root, today, old)
    sharedlists.write_if_changed(path, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
