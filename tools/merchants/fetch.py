"""Downloads the public sources of the merchant list into build/merchant_list/raw/ (spec 0112).

Developer side only. Standard library only. The one place of this project that uses the network
for the list; nothing under src/ does. Every request carries a generic client name and no personal
value. Usage: uv run python scripts/merchant_list/fetch.py [--raw <folder>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "build" / "merchant_list" / "raw"
CLIENT = "merchant-list-curation/1 (public data, one time)"
NSI_VERSION = "9.0.20261121"
NSI_BASE = f"https://cdn.jsdelivr.net/npm/name-suggestion-index@{NSI_VERSION}"
WANTED_GROUPS = (
    "brands/shop/",
    "brands/amenity/",
    "brands/office/",
    "brands/public_transport/",
)
PAGES = {
    "license_greggles.txt": "https://raw.githubusercontent.com/greggles/mcc-codes/main/README.md",
    "license_greggles_repo.json": "https://api.github.com/repos/greggles/mcc-codes",
    "license_maximbilan_repo.json": "https://api.github.com/repos/maximbilan/mcc",
    "license_maximbilan.txt": "https://raw.githubusercontent.com/maximbilan/mcc/main/LICENSE",
    "page_wz2008.html": "https://www.destatis.de/DE/Methoden/Klassifikationen/Gueter-Wirtschaftsklassifikationen/klassifikation-wz-2008.html",
    "page_destatis_copyright.html": "https://www.destatis.de/DE/Service/Rechtliches/rechtliche-hinweise.html",
    "page_bundesbank_bankleitzahlen.html": "https://www.bundesbank.de/de/aufgaben/unbarer-zahlungsverkehr/serviceangebot/bankleitzahlen/download-bankleitzahlen-602592",
    "page_bundesbank_copyright.html": "https://www.bundesbank.de/de/service/rechtliche-hinweise",
}


def get(url: str, *, retries: int = 2) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": CLIENT})  # noqa: S310
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310
                data: bytes = answer.read()
                return data
        except urllib.error.HTTPError as error:
            if attempt == retries or error.code not in (429, 503):
                raise
            time.sleep(int(error.headers.get("Retry-After") or 20) + 5)
        except urllib.error.URLError, TimeoutError:
            if attempt == retries:
                raise
            time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


def save(raw: Path, name: str, data: bytes) -> None:
    (raw / name).write_bytes(data)
    print(f"  {name}  {len(data)} bytes  sha256 {hashlib.sha256(data).hexdigest()}")


def fetch_nsi(raw: Path) -> None:
    save(raw, "nsi.json", get(f"{NSI_BASE}/dist/json/nsi.min.json"))
    save(raw, "nsi_license.md", get(f"{NSI_BASE}/LICENSE.md"))


def german_brand_qids(raw: Path) -> list[str]:
    """Wikidata ids of the brands of the wanted groups that are present in Germany."""
    tree = json.loads((raw / "nsi.json").read_text("utf-8"))["nsi"]
    found: set[str] = set()
    for path, group in tree.items():
        if not path.startswith(WANTED_GROUPS):
            continue
        for item in group["items"]:
            place = item.get("locationSet", {})
            if "de" in place.get("include", []) or (
                "001" in place.get("include", [])
                and "de" not in place.get("exclude", [])
            ):
                qid = item.get("tags", {}).get("brand:wikidata")
                if qid:
                    found.add(qid)
    return sorted(found, key=lambda q: int(q[1:]))


def fetch_wikidata(raw: Path) -> None:
    """Labels, parent organization (P749), industry (P452) and LEI (P1278) of each brand."""
    qids = german_brand_qids(raw)
    print(f"  {len(qids)} brand ids from the name suggestion index")
    entities: dict[str, object] = {}
    for start in range(0, len(qids), 50):
        batch = qids[start : start + 50]
        query = urllib.parse.urlencode(
            {
                "action": "wbgetentities",
                "format": "json",
                "ids": "|".join(batch),
                "props": "labels|claims",
                "languages": "de|en",
            }
        )
        answer = json.loads(
            get(f"https://www.wikidata.org/w/api.php?{query}", retries=6)
        )
        for qid, entity in answer.get("entities", {}).items():
            claims = entity.get("claims", {})
            entities[qid] = {
                "label_de": entity.get("labels", {}).get("de", {}).get("value"),
                "label_en": entity.get("labels", {}).get("en", {}).get("value"),
                "parent": _ids(claims, "P749"),
                "industry": _ids(claims, "P452"),
                "lei": _values(claims, "P1278"),
            }
        time.sleep(3)
    save(raw, "wikidata.json", json.dumps(entities, sort_keys=True).encode())


def _ids(claims: dict[str, list[dict[str, object]]], prop: str) -> list[str]:
    out: list[str] = []
    for claim in claims.get(prop, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")  # type: ignore[attr-defined]
        if isinstance(value, dict) and "id" in value:
            out.append(str(value["id"]))
    return out


def _values(claims: dict[str, list[dict[str, object]]], prop: str) -> list[str]:
    out: list[str] = []
    for claim in claims.get(prop, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")  # type: ignore[attr-defined]
        if isinstance(value, str):
            out.append(value)
    return out


def fetch_gleif(raw: Path) -> None:
    """Legal names for the LEIs that Wikidata gave."""
    entities = json.loads((raw / "wikidata.json").read_text("utf-8"))
    leis = sorted({lei for e in entities.values() for lei in e["lei"]})
    print(f"  {len(leis)} LEIs from Wikidata")
    names: dict[str, str] = {}
    for start in range(0, len(leis), 100):
        batch = leis[start : start + 100]
        query = urllib.parse.urlencode(
            {"filter[lei]": ",".join(batch), "page[size]": "100"}, safe="[],"
        )
        answer = json.loads(get(f"https://api.gleif.org/api/v1/lei-records?{query}"))
        for record in answer.get("data", []):
            attributes = record["attributes"]
            names[attributes["lei"]] = attributes["entity"]["legalName"]["name"]
        time.sleep(1)
    save(raw, "gleif.json", json.dumps(names, sort_keys=True).encode())


def fetch_pages(raw: Path) -> None:
    for name, url in PAGES.items():
        try:
            save(raw, name, get(url, retries=1))
        except (urllib.error.URLError, TimeoutError) as error:
            print(f"  FAILED {name}: {error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw", type=Path, default=RAW)
    raw: Path = parser.parse_args(argv).raw
    raw.mkdir(parents=True, exist_ok=True)
    steps: list[tuple[str, Callable[[Path], None]]] = [
        ("name suggestion index", fetch_nsi),
        ("wikidata", fetch_wikidata),
        ("gleif", fetch_gleif),
        ("license pages", fetch_pages),
    ]
    failed = 0
    for title, step in steps:
        print(title)
        try:
            step(raw)
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            KeyError,
        ) as error:
            failed += 1
            print(f"  FAILED: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
