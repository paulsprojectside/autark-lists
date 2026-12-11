"""Asks one HEAD request per model address (spec 0134, AC-11). Never downloads a model.

python tools/check_models.py [--root PATH]
"""

import argparse
import sys
import tomllib
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path

import sharedlists

Head = Callable[[str], tuple[int, int | None]]
USER_AGENT = "shared-lists-tools"


def http_head(address: str) -> tuple[int, int | None]:
    request = urllib.request.Request(  # noqa: S310
        address, method="HEAD", headers={"User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310
            headers = answer.headers
            raw = headers.get("x-linked-size") or headers.get("Content-Length")
            return answer.status, int(raw) if raw and raw.isdigit() else None
    except urllib.error.HTTPError as error:
        return error.code, None
    except urllib.error.URLError, OSError:
        return 0, None


def check_optional(entry: dict[str, object]) -> list[str]:
    """The three optional keys of spec 0150: `parameters` (at most 12 characters),
    `quantization` (at most 16) and `context_tokens` (1 to 10 000 000)."""
    problems: list[str] = []
    for key, most in (("parameters", 12), ("quantization", 16)):
        value = entry.get(key)
        if value is not None and (
            not isinstance(value, str) or not 1 <= len(value) <= most
        ):
            problems.append(f"{entry.get('file_name')}: {key}")
    context = entry.get("context_tokens")
    if context is not None and (
        not isinstance(context, int)
        or isinstance(context, bool)
        or not 1 <= context <= 10_000_000
    ):
        problems.append(f"{entry.get('file_name')}: context_tokens")
    return problems


def run(root: Path, head: Head) -> list[str]:
    path = root / "models" / "models.toml"
    data = tomllib.loads(path.read_text("utf-8"))
    failures: list[str] = []
    for entry in data.get("model", []):
        failures.extend(check_optional(entry))
        status, length = head(entry["address"])
        if status != 200:
            failures.append(f"{entry['file_name']}: {status}")
        elif length != entry["size"]:
            failures.append(f"{entry['file_name']}: {length}")
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=sharedlists.default_root())
    args = parser.parse_args(argv)
    failures = run(args.root, http_head)
    for line in failures:
        print(line)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
