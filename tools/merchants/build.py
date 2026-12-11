"""Builds the proposal in proposals/merchants/ from build/merchant_list/draft.csv.

No network. Applies mapping.toml and exclude.toml (spec 0112, D-292 point 9), makes patterns,
keeps only rows whose tags give one category, sorts by id, writes the list and its manifest and
checks the result. Usage (from tools/): python -m merchants.build [--day YYYY-MM-DD] [--out FOLDER]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
import sys
import tomllib
from collections import Counter
from datetime import date
from pathlib import Path

from .listkeys import (
    GENERIC_WORDS,
    is_digit_pattern,
    merchant_key,
    name_key,
    pattern_ok,
)

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DRAFT = ROOT / "build" / "merchant_list" / "draft.csv"
LIST = ROOT / "merchants" / "merchants.csv"
KEYS = ROOT / "keys" / "category_keys.csv"
PROPOSAL = ROOT / "proposals" / "merchants"
COLUMNS = [
    "id",
    "name",
    "aliases",
    "pattern",
    "legal_name",
    "lei",
    "wikidata",
    "parent_wikidata",
    "wz2008",
    "osm_tag",
    "mcc",
    "bic",
    "category",
    "tags",
    "sources",
    "checked",
]
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_PATTERNS = 10
_BAD_START = ("=", "+", "-", "@")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_QID = re.compile(r"Q\d+")
_LEI = re.compile(r"[0-9A-Z]{20}")


def clean(text: str) -> str:
    return _CONTROL.sub(" ", text).strip()


def safe_text(text: str) -> bool:
    return bool(text) and not text.startswith(_BAD_START) and not _CONTROL.search(text)


def load_rules() -> tuple[dict[str, str], set[str], set[str]]:
    mapping = tomllib.loads((HERE / "mapping.toml").read_text("utf-8"))["osm_tag"]
    exclude = tomllib.loads((HERE / "exclude.toml").read_text("utf-8"))
    return mapping, set(exclude["tags"]), {name_key(b) for b in exclude["brands"]}


def _exclude() -> dict[str, object]:
    return tomllib.loads((HERE / "exclude.toml").read_text("utf-8"))


def name_excluded(row: dict[str, str], stats: Counter[str]) -> bool:
    """Brand prefixes (all sources) and the name regex (rows not from the name suggestion index)."""
    rules = _exclude()
    names = [
        name_key(row["name"]),
        *[name_key(a) for a in row["aliases"].split("|") if a],
    ]
    prefixes = tuple(name_key(p) for p in rules.get("brand_prefixes", []))  # type: ignore[attr-defined]
    if any(n == p or n.startswith(p + " ") for n in names for p in prefixes):
        stats["excluded_prefix"] += 1
        return True
    if row.get("origin", "nsi") != "nsi":
        drop = re.compile(str(rules["drop_name_regex"]), re.IGNORECASE)
        if drop.search(row["name"]):
            stats["excluded_name_rule"] += 1
            return True
    return False


def known_ids(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Ids of the committed list by wikidata and by name, so that ids stay stable."""
    by_wikidata: dict[str, str] = {}
    by_name: dict[str, str] = {}
    if path.exists():
        for row in csv.DictReader(path.read_text("utf-8").splitlines()):
            if row["wikidata"]:
                by_wikidata[row["wikidata"]] = row["id"]
            by_name[row["name"]] = row["id"]
    return by_wikidata, by_name


def candidates(rows: list[dict[str, str]]) -> tuple[list[dict[str, str]], Counter[str]]:
    mapping, bad_tags, bad_brands = load_rules()
    stats: Counter[str] = Counter()
    kept: list[dict[str, str]] = []
    for row in rows:
        tags = row["osm_tags"].split("|")
        if name_excluded(row, stats):
            continue
        if row.get("category"):
            # a company without a shop: its group of wikidata_groups.toml gave the category
            if name_key(row["name"]) in bad_brands or any(
                name_key(a) in bad_brands for a in row["aliases"].split("|") if a
            ):
                stats["excluded_brand"] += 1
                continue
            kept.append({**row, "osm_tag": ""})
            continue
        if name_key(row["name"]) in bad_brands or any(
            name_key(a) in bad_brands for a in row["aliases"].split("|") if a
        ):
            stats["excluded_brand"] += 1
            continue
        if any(t in bad_tags for t in tags):
            stats["excluded_tag"] += 1
            continue
        mapped = {t: mapping[t] for t in tags if t in mapping}
        if not mapped:
            stats["no_category"] += 1
            continue
        if len(set(mapped.values())) > 1 or len(mapped) != len(tags):
            stats["ambiguous"] += 1
            continue
        tag = sorted(mapped)[0]
        kept.append({**row, "osm_tag": tag, "category": mapped[tag]})
    return kept, stats


# Single words of 3 or 4 letters that are brands and not also common words or names (Assumed, A-C1).
SHORT_KEEP = frozenset(
    [
        "lidl",
        "rewe",
        "obi",
        "spar",
        "kfc",
        "jet",
        "agip",
        "jysk",
        "tui",
        "zara",
        "nike",
        "sony",
        "vans",
        "wmf",
        "ecco",
        "nkd",
        "ccc",
        "hoka",
        "gulf",
        # famous acronyms of public transport and statutory health insurers, unique in the list
        "bvg",
        "kvb",
        "hvv",
        "mvv",
        "rmv",
        "vrr",
        "vbb",
        "aok",
        "hek",
        "ewe",
        "kvv",
        "dvb",
        "lvb",
        "üstra",
    ]
)


def precision_reason(pattern: str) -> str | None:
    """Extra rules of this curation, stricter than the check: no foreign script, no short word."""
    if any(ord(c) > 0x24F and c.isalpha() for c in pattern):
        return "script"
    if any(len(w) == 1 for w in pattern.split()):
        return "fragment"
    if " " not in pattern and len(pattern) < 5 and pattern not in SHORT_KEEP:
        return "short_word"
    return None


def make_patterns(rows: list[dict[str, str]], stats: Counter[str]) -> None:
    owners: dict[str, set[str]] = {}
    for row in rows:
        patterns: list[str] = []
        names = [row["name"], *[a for a in row["aliases"].split("|") if a]]
        names += [
            n.replace("'", "").replace("\u2019", "")
            for n in names
            if "'" in n or "\u2019" in n
        ]
        for name in names:
            key = name_key(name)
            if not key:
                continue
            reason = pattern_ok(key) or precision_reason(key)
            if reason is None:
                if key not in patterns:
                    patterns.append(key)
                continue
            plain = merchant_key(name)
            if (
                reason == "form"
                and plain
                and not is_digit_pattern(key)
                and pattern_ok(plain) is None
                and precision_reason(plain) is None
            ):
                if plain not in patterns:
                    patterns.append(plain)
                continue
            stats[f"pattern_dropped_{reason}"] += 1
        row["patterns"] = "|".join(patterns[:MAX_PATTERNS])
        spellings: list[str] = []
        for alias in (a for a in row["aliases"].split("|") if a):
            key = name_key(alias)
            if not key or pattern_ok(key) in ("length", "generic"):
                stats["alias_dropped_floor"] += 1
            elif " " not in key and len(key) < 5 and key not in SHORT_KEEP:
                stats["alias_dropped_short_word"] += 1
            else:
                spellings.append(alias)
        row["alias_list"] = "|".join(spellings)
        for pattern in patterns[:MAX_PATTERNS]:
            owners.setdefault(pattern, set()).add(row["wikidata"])
        for alias in spellings:
            owners.setdefault(name_key(alias), set()).add(row["wikidata"])
    collisions = {p for p, o in owners.items() if len(o) > 1}
    for row in rows:
        before = [a for a in row["alias_list"].split("|") if a]
        kept_aliases = [a for a in before if name_key(a) not in collisions]
        stats["alias_dropped_collision"] += len(before) - len(kept_aliases)
        row["alias_list"] = "|".join(kept_aliases)
        keep = [p for p in row["patterns"].split("|") if p and p not in collisions]
        stats["pattern_dropped_collision"] += (
            len(row["patterns"].split("|")) - len(keep) if row["patterns"] else 0
        )
        row["patterns"] = "|".join(keep)


def final_rows(
    rows: list[dict[str, str]], day: str, stats: Counter[str]
) -> list[dict[str, str]]:
    by_wikidata, by_name = known_ids(LIST)
    used = set(by_wikidata.values()) | set(by_name.values())
    next_id = 1 + max((int(i[1:]) for i in used), default=0)
    out: list[dict[str, str]] = []
    for row in sorted(rows, key=lambda r: r["name"].casefold()):
        if not row["patterns"]:
            stats["no_pattern"] += 1
            continue
        name = clean(row["name"])[:60]
        aliases = "|".join(
            clean(a) for a in row["alias_list"].split("|") if safe_text(clean(a))
        )
        if not safe_text(name) or not _QID.fullmatch(row["wikidata"]):
            stats["bad_text"] += 1
            continue
        if row["wikidata"] in by_wikidata:
            ident = by_wikidata[row["wikidata"]]
        elif name in by_name:
            ident = by_name[name]
        else:
            ident = f"m{next_id}"
            next_id += 1
        lei = row["lei"] if _LEI.fullmatch(row["lei"]) else ""
        sources = ["nsi"] if row.get("origin", "nsi") == "nsi" else []
        if row["has_wikidata"]:
            sources.append("wikidata")
        if row["has_gleif"] and row["legal_name"]:
            sources.append("gleif")
        out.append(
            {
                "id": ident,
                "name": name,
                "aliases": aliases,
                "pattern": row["patterns"],
                "legal_name": clean(row["legal_name"])
                if safe_text(clean(row["legal_name"]))
                else "",
                "lei": lei if row["has_gleif"] else "",
                "wikidata": row["wikidata"],
                "parent_wikidata": row["parent_wikidata"]
                if _QID.fullmatch(row["parent_wikidata"])
                else "",
                "wz2008": "",
                "osm_tag": row["osm_tag"],
                "mcc": "",
                "bic": "",
                "category": row["category"],
                "tags": "",
                "sources": "|".join(sources),
                "checked": day,
            }
        )
    out.sort(key=lambda r: int(r["id"][1:]))
    return out


def own_rows(
    day: str, stats: Counter[str], ids: tuple[dict[str, str], dict[str, str]]
) -> list[dict[str, str]]:
    """The hand list ``own.toml`` as rows of source ``own`` (lead decision L2). A pattern the check
    would refuse is dropped and counted; a row without a pattern is dropped."""
    wanted = tomllib.loads((HERE / "own.toml").read_text("utf-8"))["merchant"]
    _, by_name = ids
    used = set(by_name.values())
    next_id = 1 + max((int(i[1:]) for i in used), default=0)
    rows: list[dict[str, str]] = []
    for item in wanted:
        patterns: list[str] = []
        for pattern in item["patterns"]:
            reason = pattern_ok(pattern)
            if reason is not None:
                stats[f"own_pattern_dropped_{reason}"] += 1
            elif pattern not in patterns:
                patterns.append(pattern)
        if not patterns or not safe_text(item["name"]):
            stats["own_no_pattern"] += 1
            continue
        name = item["name"][:60]
        if name in by_name:
            ident = by_name[name]
        else:
            ident = f"m{next_id}"
            next_id += 1
        rows.append(
            {
                "id": ident,
                "name": name,
                "aliases": "",
                "pattern": "|".join(patterns[:MAX_PATTERNS]),
                "legal_name": "",
                "lei": "",
                "wikidata": "",
                "parent_wikidata": "",
                "wz2008": "",
                "osm_tag": "",
                "mcc": "",
                "bic": "",
                "category": item["category"],
                "tags": "",
                "sources": "own",
                "checked": day,
            }
        )
    return rows


def merge_own(
    generated: list[dict[str, str]],
    own: list[dict[str, str]],
    stats: Counter[str],
) -> list[dict[str, str]]:
    """A pattern of the hand list wins over the same pattern of a generated row."""
    mine = {p for r in own for p in r["pattern"].split("|")}
    out: list[dict[str, str]] = []
    for row in generated:
        keep = [p for p in row["pattern"].split("|") if p not in mine]
        stats["pattern_dropped_own"] += len(row["pattern"].split("|")) - len(keep)
        if not keep:
            stats["row_dropped_own"] += 1
            continue
        spellings = [a for a in row["aliases"].split("|") if a]
        kept_spellings = [a for a in spellings if name_key(a) not in mine]
        stats["alias_dropped_own"] += len(spellings) - len(kept_spellings)
        out.append(
            {**row, "pattern": "|".join(keep), "aliases": "|".join(kept_spellings)}
        )
    out.extend(own)
    out.sort(key=lambda r: int(r["id"][1:]))
    return out


def render(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def manifest(data: bytes, rows: int, version: str) -> str:
    return (
        "schema = 1\n"
        f'version = "{version}"\n'
        f'sha256 = "{hashlib.sha256(data).hexdigest()}"\n'
        f"rows = {rows}\n"
        f"bytes = {len(data)}\n"
    )


def verify(data: bytes, bookable: set[str]) -> None:
    """The reasons of AC-5 that can be checked without the application module."""
    if len(data) > MAX_BYTES:
        raise SystemExit("refused: size")
    rows = list(csv.DictReader(data.decode("utf-8").splitlines()))
    if len(rows) > MAX_ROWS:
        raise SystemExit("refused: size")
    seen_ids: set[str] = set()
    seen_patterns: set[str] = set()
    for row in rows:
        if list(row) != COLUMNS or row["id"] in seen_ids:
            raise SystemExit(f"refused: row {row['id']}")
        seen_ids.add(row["id"])
        if row["category"] not in bookable:
            raise SystemExit(f"refused: category {row['category']}")
        for pattern in row["pattern"].split("|"):
            if (
                pattern_ok(pattern) is not None
                or pattern in seen_patterns
                or pattern in GENERIC_WORDS
            ):
                raise SystemExit(f"refused: pattern {pattern!r}")
            seen_patterns.add(pattern)


def bookable_keys(path: Path = KEYS) -> set[str]:
    """The bookable category keys, from the shipped keys file of the list repository."""
    lines = path.read_text("utf-8").split("\n")[1:]
    return {line for line in lines if line}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--draft", type=Path, default=DRAFT)
    parser.add_argument("--day", default=date.today().isoformat())
    parser.add_argument("--out", type=Path, default=PROPOSAL)
    args = parser.parse_args(argv)
    drafts = list(csv.DictReader(args.draft.read_text("utf-8").splitlines()))
    stats: Counter[str] = Counter()
    kept, more = candidates(drafts)
    stats.update(more)
    make_patterns(kept, stats)
    rows = final_rows(kept, args.day, stats)
    by_wikidata, by_name = known_ids(LIST)
    own = own_rows(args.day, stats, (by_wikidata, {**by_name}))
    rows = merge_own(rows, own, stats)
    # a hand row that kept the id of a generated row that survived the merge gets a new id
    generated_ids = {r["id"] for r in rows if r["sources"] != "own"}
    clash = [r for r in rows if r["sources"] == "own" and r["id"] in generated_ids]
    if clash:
        top = max(int(r["id"][1:]) for r in rows)
        for n, r in enumerate(clash, start=1):
            r["id"] = f"m{top + n}"
        rows.sort(key=lambda r: int(r["id"][1:]))
    data = render(rows)
    verify(data, bookable_keys())
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "merchants.csv").write_bytes(data)
    (args.out / "merchants.toml").write_text(
        manifest(data, len(rows), args.day), "utf-8"
    )
    print(f"{len(drafts)} drafted, {len(rows)} rows written ({len(data)} bytes)")
    for reason, count in sorted(stats.items()):
        print(f"  dropped {reason}: {count}")
    print("  per category:", dict(Counter(r["category"] for r in rows).most_common()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
