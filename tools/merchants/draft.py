"""Joins the raw files into build/merchant_list/draft.csv (spec 0112). No network.

One row per Wikidata brand of the name suggestion index that has a presence in Germany in a wanted
group: its names, its osm tags (all of them, ``|`` separated), the parent organization, the LEI and
the legal name of GLEIF when Wikidata names one. Usage: uv run python scripts/merchant_list/draft.py
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "build" / "merchant_list" / "raw"
DRAFT = ROOT / "build" / "merchant_list" / "draft.csv"
COLUMNS = [
    "wikidata",
    "name",
    "aliases",
    "osm_tags",
    "parent_wikidata",
    "lei",
    "legal_name",
    "has_wikidata",
    "has_gleif",
    "origin",
    "category",
]
GROUPS = ("brands/shop/", "brands/amenity/", "brands/office/")


def in_germany(item: dict[str, object]) -> bool:
    place: dict[str, list[str]] = item.get("locationSet", {})  # type: ignore[assignment]
    include = place.get("include", [])
    return "de" in include or (
        "001" in include and "de" not in place.get("exclude", [])
    )


def draft(raw: Path) -> list[dict[str, str]]:
    tree = json.loads((raw / "nsi.json").read_text("utf-8"))["nsi"]
    wikidata = json.loads((raw / "wikidata.json").read_text("utf-8"))
    gleif = json.loads((raw / "gleif.json").read_text("utf-8"))
    brands: dict[str, dict[str, object]] = {}
    for path, group in sorted(tree.items()):
        if not path.startswith(GROUPS):
            continue
        for item in group["items"]:
            tags = item.get("tags", {})
            qid = tags.get("brand:wikidata")
            if not qid or not in_germany(item):
                continue
            key = path.split("/")[1]
            value = path.split("/")[2]
            entry = brands.setdefault(qid, {"names": [], "tags": set()})
            entry["tags"].add(f"{key}={value}")  # type: ignore[attr-defined]
            names: list[str] = entry["names"]  # type: ignore[assignment]
            for name in (item["displayName"], tags.get("brand"), tags.get("brand:de")):
                if name and name not in names:
                    names.append(name)
            for name in item.get("matchNames", []):
                if name not in names:
                    names.append(name)
    rows: list[dict[str, str]] = []
    for qid, entry in sorted(brands.items(), key=lambda kv: int(kv[0][1:])):
        names = entry["names"]  # type: ignore[assignment]
        wd = wikidata.get(qid, {})
        leis = wd.get("lei", [])
        lei = leis[0] if len(leis) == 1 else ""
        parents = wd.get("parent", [])
        rows.append(
            {
                "wikidata": qid,
                "name": names[0],
                "aliases": "|".join(n for n in names[1:] if "|" not in n),
                "osm_tags": "|".join(sorted(str(t) for t in entry["tags"])),  # type: ignore[attr-defined]
                "parent_wikidata": parents[0] if parents else "",
                "lei": lei,
                "legal_name": gleif.get(lei, "") if lei else "",
                "has_wikidata": "1" if qid in wikidata else "",
                "has_gleif": "1" if lei and lei in gleif else "",
                "origin": "nsi",
                "category": "",
            }
        )
    return rows + extra_rows({r["wikidata"] for r in rows}, raw)


def extra_rows(known: set[str], raw: Path) -> list[dict[str, str]]:
    """Companies without a shop (fetch_more.py): their category comes from their group (D-293)."""
    path = raw / "wikidata_extra.json"
    if not path.exists():
        return []
    extra = json.loads(path.read_text("utf-8"))
    gleif = json.loads((raw / "gleif_extra.json").read_text("utf-8"))
    rows: list[dict[str, str]] = []
    for qid, item in sorted(extra.items(), key=lambda kv: int(kv[0][1:])):
        if qid in known:
            continue
        names = [n for n in (item["label_de"], item["label_en"], *item["aliases"]) if n]
        names = [n for i, n in enumerate(names) if "|" not in n and n not in names[:i]]
        if not names:
            continue
        lei = item["lei"][0] if len(item["lei"]) == 1 else ""
        rows.append(
            {
                "wikidata": qid,
                "name": names[0],
                "aliases": "|".join(names[1:]),
                "osm_tags": "",
                "parent_wikidata": item["parent"][0] if item["parent"] else "",
                "lei": lei,
                "legal_name": gleif.get(lei, "") if lei else "",
                "has_wikidata": "1",
                "has_gleif": "1" if lei and lei in gleif else "",
                "origin": item["group"],
                "category": item["category"],
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw", type=Path, default=RAW)
    parser.add_argument("--out", type=Path, default=DRAFT)
    args = parser.parse_args(argv)
    rows = draft(args.raw)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} brands written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
