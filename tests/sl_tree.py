"""A small, invented, good tree for the tests of the folder (no real data)."""

import hashlib
import json
from datetime import date
from pathlib import Path

import sharedlists

TODAY = date(2026, 12, 2)
ISIN_STOCK = "US0378331005"
ISIN_ETF = "IE00B4L5Y983"
MERCHANT_HEADER = sharedlists.MERCHANT_COLUMNS


def put(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def merchant_files(root: Path) -> None:
    row = (
        "m1,Shop,,shop,,,,,,,,,groceries_drugstore,,own,2026-11-27\n"
        "m2,Cafe,,cafe,,,,,,,,,restaurants_cafes,,own,2026-11-27\n"
    )
    text = MERCHANT_HEADER + "\n" + row
    put(root, "merchants/merchants.csv", text)
    digest = hashlib.sha256(text.encode()).hexdigest()
    put(
        root,
        "merchants/merchants.toml",
        f'schema = 1\nversion = "2026-11-27"\nsha256 = "{digest}"\n'
        f"rows = 2\nbytes = {len(text.encode())}\n",
    )


def package(package_id: str) -> dict[str, object]:
    manifest: dict[str, object] = {"id": package_id, "license": "CC0-1.0", "name": "x"}
    definitions: dict[str, object] = {"types": []}
    body = json.dumps(
        {"definitions": definitions, "manifest": manifest},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return {
        "format": sharedlists.PACKAGE_FORMAT,
        "format_version": sharedlists.PACKAGE_FORMAT_VERSION,
        "package_sha256": hashlib.sha256(body.encode()).hexdigest(),
        "manifest": manifest,
        "definitions": definitions,
    }


def write_package(root: Path, package_id: str) -> None:
    put(
        root,
        f"templates/packages/{package_id}/package.json",
        json.dumps(package(package_id), sort_keys=True),
    )


def make_tree(root: Path, *, manifest: bool = True) -> Path:
    put(
        root,
        "keys/category_keys.csv",
        "category_key\ngroceries_drugstore\nrestaurants_cafes\nsalary\n",
    )
    merchant_files(root)
    put(
        root,
        "models/models.toml",
        'format = 1\n[[model]]\nname = "A"\nfile_name = "a.gguf"\nsize = 10\n'
        'address = "https://example.org/a.gguf"\nlicense = "MIT"\n'
        f'sha256 = "{"a" * 64}"\n',
    )
    put(
        root,
        "codes/mcc.csv",
        f"{sharedlists.CODE_HEADER}\nmcc,5411,any,groceries_drugstore,Grocery\n",
    )
    put(
        root,
        "codes/iso20022.csv",
        f"{sharedlists.CODE_HEADER}\niso_purpose,SALA,credit,salary,Salary\n",
    )
    put(
        root,
        "codes/countries.csv",
        "country,region,name\nDE,germany,Germany\nFR,europe,France\n",
    )
    put(
        root,
        "securities/securities.csv",
        f"{sharedlists.SECURITIES_HEADER}\n"
        f"{ISIN_ETF},,World ETF,etf,1,world,IWDA.AS,EUR,2026-11-01\n"
        f"{ISIN_STOCK},,Apple,stock,1,,AAPL,USD,2026-11-01\n",
    )
    put(
        root,
        "fx/ecb_rates.csv",
        "date,currency,rate\n2026-11-30,JPY,160.5\n2026-10-01,USD,1.1\n2026-11-30,USD,1.05\n",
    )
    for name in sharedlists.ASSET_CLASSES:
        put(root, f"prices/{name}.csv", sharedlists.PRICES_HEADER + "\n")
    put(
        root,
        "prices/etf.csv",
        f"{sharedlists.PRICES_HEADER}\n2026-09-01,{ISIN_ETF},90,EUR\n"
        f"2026-11-30,{ISIN_ETF},100.5,EUR\n",
    )
    put(
        root,
        "prices/stock.csv",
        f"{sharedlists.PRICES_HEADER}\n2026-11-30,{ISIN_STOCK},200,USD\n",
    )
    put(
        root,
        "release/latest.toml",
        'format = 1\nversion = "0.19.0"\ndate = "2026-12-02"\n',
    )
    sharedlists.build_all_views(root)
    if manifest:
        sharedlists.write_if_changed(
            root / "manifest.toml", sharedlists.build_manifest_text(root, TODAY, None)
        )
    return root
