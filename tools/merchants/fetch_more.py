"""Companies without a shop for the merchant list (D-293, spec 0112 AC-4): public queries.

Developer side only, run once by hand, standard library only. Same rules as fetch.py: generic
client name, back off on HTTP 429 and 503, certificates always checked. Reads
wikidata_groups.toml, finds the items of each group (SPARQL by class, plus the Wikidata search
for the utilities), keeps those that match the name rules, loads their labels, aliases, parent,
LEI and industry, then the legal names of the LEIs from GLEIF. Writes
build/merchant_list/raw/wikidata_extra.json and gleif_extra.json.
Usage: uv run python scripts/merchant_list/fetch_more.py [--raw <folder>] [--groups a,b]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import tomllib
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any

from .fetch import RAW, _ids, _values, get, save

HERE = Path(__file__).resolve().parent
SPARQL = "https://query.wikidata.org/sparql"
API = "https://www.wikidata.org/w/api.php"
GERMANY = "wd:Q183"


def sparql(query: str) -> list[dict[str, dict[str, str]]]:
    url = f"{SPARQL}?{urllib.parse.urlencode({'format': 'json', 'query': query})}"
    answer = json.loads(get(url, retries=8))
    time.sleep(2)
    return answer["results"]["bindings"]  # type: ignore[no-any-return]


def qid_of(binding: dict[str, str]) -> str:
    return binding["value"].rsplit("/", 1)[-1]


def by_class(group: dict[str, Any]) -> set[str]:
    """One small query per class and per way of naming Germany (no query hits the time limit)."""
    branches = [
        f"?c wdt:P17 {GERMANY}",
        f"?c wdt:P495 {GERMANY}",
    ]
    if group["scope"] == "de_or_dewiki":
        branches.append(
            "?link schema:about ?c ; schema:isPartOf <https://de.wikipedia.org/>"
        )
    found: set[str] = set()
    for cls in group["classes"]:
        for branch in branches:
            query = (
                f"SELECT DISTINCT ?c WHERE {{ ?c wdt:P31/wdt:P279* wd:{cls} . "
                f"FILTER NOT EXISTS {{ ?c wdt:P576 ?end }} {branch} }}"
            )
            try:
                found |= {qid_of(b["c"]) for b in sparql(query)}
            except urllib.error.HTTPError as error:
                print(f"    PART FAILED {cls} / {branch}: {error.code}")
    return found


def search(term: str, limit: int = 600) -> list[str]:
    found: list[str] = []
    offset = 0
    while offset < limit:
        query = urllib.parse.urlencode(
            {
                "action": "query",
                "list": "search",
                "srsearch": f"{term} haswbstatement:P17=Q183",
                "srnamespace": 0,
                "srlimit": 50,
                "sroffset": offset,
                "format": "json",
            }
        )
        answer = json.loads(get(f"{API}?{query}", retries=8))
        found += [hit["title"] for hit in answer["query"]["search"]]
        time.sleep(1.5)
        if "continue" not in answer:
            break
        offset = answer["continue"]["sroffset"]
    return found


def of_classes(qids: list[str], classes: list[str]) -> set[str]:
    """The qids that are an instance of one of the classes or a subclass of it."""
    keep: set[str] = set()
    wanted = " ".join(f"wd:{c}" for c in classes)
    for start in range(0, len(qids), 150):
        values = " ".join(f"wd:{q}" for q in qids[start : start + 150])
        query = (
            f"SELECT DISTINCT ?c WHERE {{ VALUES ?c {{ {values} }} VALUES ?cls {{ {wanted} }} "
            "?c wdt:P31/wdt:P279* ?cls . FILTER NOT EXISTS { ?c wdt:P576 ?end } }"
        )
        keep |= {qid_of(b["c"]) for b in sparql(query)}
    return keep


def entities(qids: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for start in range(0, len(qids), 50):
        query = urllib.parse.urlencode(
            {
                "action": "wbgetentities",
                "format": "json",
                "ids": "|".join(qids[start : start + 50]),
                "props": "labels|aliases|claims",
                "languages": "de|en",
            }
        )
        answer = json.loads(get(f"{API}?{query}", retries=8))
        for qid, entity in answer.get("entities", {}).items():
            claims = entity.get("claims", {})
            out[qid] = {
                "label_de": entity.get("labels", {}).get("de", {}).get("value"),
                "label_en": entity.get("labels", {}).get("en", {}).get("value"),
                "aliases": [
                    a["value"]
                    for lang in ("de", "en")
                    for a in entity.get("aliases", {}).get(lang, [])
                ],
                "parent": _ids(claims, "P749"),
                "industry": _ids(claims, "P452"),
                "lei": _values(claims, "P1278"),
            }
        time.sleep(3)
    return out


def matches(rx: str | None, entity: dict[str, Any]) -> bool:
    if not rx:
        return True
    labels = [entity.get("label_de"), entity.get("label_en")]
    return any(label and re.search(rx, label, re.IGNORECASE) for label in labels)


def run(raw: Path, only: set[str] | None = None) -> None:
    """``only`` renews just those groups and keeps the others of the file already written."""
    config = tomllib.loads((HERE / "wikidata_groups.toml").read_text("utf-8"))["group"]
    picked: dict[str, dict[str, str]] = {}
    if only and (raw / "wikidata_extra.json").exists():
        old = json.loads((raw / "wikidata_extra.json").read_text("utf-8"))
        picked = {q: v for q, v in old.items() if v["group"] not in only}
    for group in config:
        name = group["name"]
        if only and name not in only:
            continue
        by_query = by_class(group)
        print(f"  {name}: {len(by_query)} by class")
        by_term: set[str] = set()
        for term in group.get("search", []):
            by_term |= set(search(term))
        if by_term:
            by_term = of_classes(
                sorted(by_term), group.get("search_classes", group["classes"])
            )
        print(f"  {name}: {len(by_term)} by search")
        everything = sorted(by_query | by_term, key=lambda q: int(q[1:]))
        loaded = entities(everything)
        kept = 0
        for qid in everything:
            entity = loaded.get(qid)
            if not entity or not (entity["label_de"] or entity["label_en"]):
                continue
            if group.get("name_regex") and not matches(group["name_regex"], entity):
                continue
            if group.get("drop_regex") and matches(group["drop_regex"], entity):
                continue
            if qid in picked:
                continue
            picked[qid] = {**entity, "group": name, "category": group["category"]}
            kept += 1
        print(f"  {name}: {kept} kept")
    save(raw, "wikidata_extra.json", json.dumps(picked, sort_keys=True).encode())
    leis = sorted({lei for e in picked.values() for lei in e["lei"]})
    print(f"  {len(leis)} LEIs")
    names: dict[str, str] = {}
    for start in range(0, len(leis), 100):
        query = urllib.parse.urlencode(
            {"filter[lei]": ",".join(leis[start : start + 100]), "page[size]": "100"},
            safe="[],",
        )
        answer = json.loads(get(f"https://api.gleif.org/api/v1/lei-records?{query}"))
        for record in answer.get("data", []):
            attributes = record["attributes"]
            names[attributes["lei"]] = attributes["entity"]["legalName"]["name"]
        time.sleep(1)
    save(raw, "gleif_extra.json", json.dumps(names, sort_keys=True).encode())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw", type=Path, default=RAW)
    parser.add_argument("--groups", help="comma separated group names to renew")
    args = parser.parse_args(argv)
    raw: Path = args.raw
    raw.mkdir(parents=True, exist_ok=True)
    try:
        run(raw, set(args.groups.split(",")) if args.groups else None)
    except (
        urllib.error.URLError,
        TimeoutError,
        OSError,
        ValueError,
        KeyError,
    ) as error:
        print(f"  FAILED: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
