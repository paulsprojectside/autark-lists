"""Keeps fx/ecb_rates.csv current from the ECB archive (spec 0134, AC-8).

    python tools/fetch_ecb.py [--root PATH] [--archive FILE] [--out FILE]

Without ``--archive`` the one download of the archive (the ZIP ``eurofxref-hist.zip``)
happens here, and only here. Rows from
2000-01-01 on, every rate in the canonical number form. A failed download writes nothing and
ends with 1.
"""

import argparse
import csv
import io
import sys
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path

import sharedlists

ARCHIVE_ADDRESS = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
CSV_NAME = "eurofxref-hist.csv"
USER_AGENT = "shared-lists-tools"


def unpack(data: bytes) -> str:
    """The text of ``eurofxref-hist.csv`` inside the published ZIP, or a plain CSV as it is."""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        return data.decode("utf-8")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(CSV_NAME).decode("utf-8")


def download() -> str:
    request = urllib.request.Request(
        ARCHIVE_ADDRESS, headers={"User-Agent": USER_AGENT}
    )
    with urllib.request.urlopen(request, timeout=60) as answer:  # noqa: S310
        return unpack(bytes(answer.read()))


def merge(existing: str, archive: str) -> str:
    """The new text of the rates file from the old one and the wide archive."""
    stored: dict[tuple[str, str], str] = {}
    last: dict[str, str] = {}
    for line in existing.split("\n")[1:]:
        cells = line.split(",")
        if len(cells) == 3:
            stored[(cells[1], cells[0])] = cells[2]
            last[cells[1]] = max(last.get(cells[1], ""), cells[0])
    table = list(csv.reader(io.StringIO(archive, newline="")))
    header = [cell.strip() for cell in table[0]] if table else []
    floor = sharedlists.RATES_FLOOR.isoformat()
    for cells in table[1:]:
        if not cells:
            continue
        day = cells[0].strip()
        if sharedlists.valid_day(day) is None or day < floor:
            continue
        for index, currency in enumerate(header[1:], start=1):
            if (
                index >= len(cells)
                or currency == ""
                or currency == "EUR"
                or len(currency) != 3
                or day <= last.get(currency, "")
            ):
                continue
            text = sharedlists.rate_text(cells[index])
            if text is not None:
                stored[(currency, day)] = text
    out = [sharedlists.RATES_HEADER]
    out.extend(
        f"{day},{currency},{rate}" for (currency, day), rate in sorted(stored.items())
    )
    return "\n".join(out) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=sharedlists.default_root())
    parser.add_argument("--archive", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    out = args.out or args.root / "fx" / "ecb_rates.csv"
    try:
        archive = (
            unpack(args.archive.read_bytes())
            if args.archive is not None
            else download()
        )
    except OSError, ValueError, KeyError, zipfile.BadZipFile:
        print("fetch_ecb: the archive could not be read", file=sys.stderr)
        return 1
    existing = out.read_text("utf-8") if out.is_file() else ""
    sharedlists.write_if_changed(out, merge(existing, archive))
    return 0


if __name__ == "__main__":
    sys.exit(main())
