"""The formats, checks and builders of the shared lists (spec 0134). Pure, no network.

Standard library only. This file is read in two repositories: the application's and the
list repository, so it must name nothing of the application (AC-14).
"""

import csv
import hashlib
import io
import json
import math
import os
import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final, NamedTuple

RECENT_DAYS = 45
ASSET_CLASSES = ("stock", "etf", "fund", "bond", "commodity", "derivative")
REGION_LABELS = (
    "world",
    "north_america",
    "europe",
    "emerging_markets",
    "asia_pacific",
    "latin_america",
    "middle_east_africa",
    "germany",
    "united_states",
    "united_kingdom",
    "switzerland",
    "japan",
    "china",
    "other",
)
SYMBOL_PATTERN = r"^[A-Z0-9][A-Z0-9.-]{0,19}$"
APP_VERSION_PATTERN = r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}"
BANK_CODE_SCHEMES = ("iso_purpose", "btc")
PACKAGE_TOP_KEYS = (
    "format",
    "format_version",
    "package_sha256",
    "manifest",
    "definitions",
)
PACKAGE_FORMAT = "personal-finance-template"
PACKAGE_FORMAT_VERSION = 1
CATALOG_FORMAT = "personal-finance-template-catalog"

MAX_FILE_BYTES = 8_388_608
RATES_FLOOR = date(2000, 1, 1)
PRICES_FLOOR = date(2010, 1, 1)
FRESH_DAYS = 10

MERCHANT_COLUMNS = (
    "id,name,aliases,pattern,legal_name,lei,wikidata,parent_wikidata,wz2008,"
    "osm_tag,mcc,bic,category,tags,sources,checked"
)
CODE_HEADER = "scheme,code,direction,category_key,note"
SECURITIES_HEADER = "isin,wkn,name,asset_class,prices,region,symbol,currency,found"
SECURITIES_PATH = "securities/securities.csv"
OLD_SECURITIES_PATHS = (
    "securities/universe.csv",
    "securities/regions.csv",
    "securities/symbols.csv",
)
NO_SYMBOL = "none"
UNIVERSE_HEADER = "isin,wkn,name,asset_class,prices"
REGIONS_HEADER = "isin,region"
SYMBOLS_HEADER = "isin,source,symbol,currency,found"
COUNTRIES_HEADER = "country,region,name"
RATES_HEADER = "date,currency,rate"
RATE_INDEX_HEADER = "currency,first_day,last_day,rows,sha256"
RATE_RECENT_HEADER = "date,currency,rate"
PRICES_HEADER = "date,isin,close,currency"
PRICE_INDEX_HEADER = "isin,wkn,asset_class,currency,first_day,last_day,rows,sha256"
KEYS_HEADER = "category_key"

_NUMBER = re.compile(r"(0|[1-9][0-9]*)(\.[0-9]{0,9}[1-9])?")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_IBAN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}(?![A-Z0-9])")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
_SHA = re.compile(r"[0-9a-f]{64}")
_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
_VERSION = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(\.[0-9]+)?")
_BAD_START = ("=", "+", "-", "@")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    code: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.code}"


@dataclass(frozen=True)
class ListSpec:
    id: str
    schema: int
    paths: tuple[str, ...]


def _prices(name: str) -> ListSpec:
    return ListSpec(f"prices_{name}", 1, (f"prices/{name}.csv",))


LISTS: tuple[ListSpec, ...] = (
    ListSpec("merchants", 1, ("merchants/merchants.csv", "merchants/merchants.toml")),
    ListSpec("models", 1, ("models/models.toml",)),
    ListSpec("mcc", 1, ("codes/mcc.csv",)),
    ListSpec("bank_codes", 1, ("codes/iso20022.csv",)),
    ListSpec("countries", 1, ("codes/countries.csv",)),
    ListSpec("securities", 2, (SECURITIES_PATH,)),
    ListSpec("rates", 1, ("fx/index.csv", "fx/recent.csv")),
    ListSpec("rates_history", 1, ("fx/ecb_rates.csv",)),
    ListSpec("prices", 1, ("prices/index.csv", "prices/recent.csv")),
    *(_prices(name) for name in ASSET_CLASSES),
    ListSpec("templates", 1, ("templates/catalog.json",)),
    ListSpec("category_keys", 1, ("keys/category_keys.csv",)),
    ListSpec("application", 1, ("release/latest.toml",)),
)

# The nine lists of the public repository (spec 0162): in the order of ``LISTS``, without the
# securities and the prices, which stay in the private repository.
PUBLIC_LISTS: Final = (
    "merchants",
    "models",
    "mcc",
    "bank_codes",
    "countries",
    "rates",
    "rates_history",
    "templates",
    "application",
)
PUBLIC_MANIFEST_KEYS = ("format", "repository", "sequence", "issued", "list")

BUILT_FILES = (
    "prices/index.csv",
    "prices/recent.csv",
    "fx/index.csv",
    "fx/recent.csv",
    "view/closes_wide.csv",
    "templates/catalog.json",
)


# --- small pure helpers -------------------------------------------------------


def is_isin(text: str) -> bool:
    if _ISIN.fullmatch(text) is None:
        return False
    digits = "".join(str(int(char, 36)) for char in text)
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        if position % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def number_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def close_text(value: float) -> str | None:
    if not math.isfinite(value) or value <= 0:
        return None
    rounded = Decimal(repr(value)).quantize(Decimal("0.000001"), "ROUND_HALF_EVEN")
    if rounded <= 0:
        return None
    return number_text(rounded)


def rate_text(raw: str) -> str | None:
    try:
        value = Decimal(raw.strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    rounded = value.quantize(Decimal("0.000000001"), "ROUND_HALF_EVEN")
    if rounded <= 0:
        return None
    return number_text(rounded)


def valid_day(text: str) -> date | None:
    if _DAY.fullmatch(text) is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def entry_sha(lines: list[str]) -> str:
    return hashlib.sha256("".join(f"{line}\n" for line in lines).encode()).hexdigest()


def write_if_changed(path: Path, text: str) -> bool:
    data = text.encode("utf-8")
    if path.is_file() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)
    return True


def read_text(root: Path, rel: str) -> str | None:
    path = root / rel
    if not path.is_file():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None


def is_public(root: Path) -> bool:
    """True for the folder of the public repository: only it holds ``list_keys.toml``."""
    return (root / "list_keys.toml").is_file()


def active_lists(root: Path) -> tuple[ListSpec, ...]:
    if is_public(root):
        return tuple(spec for spec in LISTS if spec.id in PUBLIC_LISTS)
    return LISTS


def read_keys(root: Path) -> frozenset[str] | None:
    """The category keys, or ``None`` in the public folder, which holds no key table (its
    rows are checked against the keys when the application uses them)."""
    text = read_text(root, "keys/category_keys.csv")
    if text is None and is_public(root):
        return None
    lines = (text or "").split("\n")[1:]
    return frozenset(line for line in lines if line)


# --- reading tables -----------------------------------------------------------


Row = tuple[int, list[str]]


def _table(
    root: Path,
    rel: str,
    header: str,
    findings: list[Finding],
    *,
    quoted: bool = False,
) -> list[Row] | None:
    """The rows of a CSV file with line numbers, or None when it cannot be read."""
    path = root / rel
    if not path.is_file():
        findings.append(Finding(rel, 0, "missing"))
        return None
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        findings.append(Finding(rel, 0, "row"))
        return None
    if text.startswith("﻿") or "\r" in text or (text and not text.endswith("\n")):
        findings.append(Finding(rel, 0, "header"))
        return None
    if text.split("\n", 1)[0] != header:
        findings.append(Finding(rel, 1, "header"))
        return None
    width = header.count(",") + 1
    rows: list[Row] = []
    if quoted:
        reader = csv.reader(io.StringIO(text, newline=""))
        try:
            next(reader)
            for cells in reader:
                rows.append((reader.line_num, cells))
        except csv.Error:
            findings.append(Finding(rel, 0, "row"))
            return None
    else:
        for number, line in enumerate(text.split("\n")[1:-1], start=2):
            rows.append((number, line.split(",")))
    good: list[Row] = []
    for number, cells in rows:
        if len(cells) != width or any(
            cell.startswith(_BAD_START)
            or _CONTROL.search(cell)
            or (not quoted and '"' in cell)
            for cell in cells
        ):
            findings.append(Finding(rel, number, "row"))
            continue
        good.append((number, cells))
    return good


def _order(
    keys: list[tuple[int, Any]],
    rel: str,
    findings: list[Finding],
    *,
    strict: bool = True,
) -> None:
    previous: Any = None
    for number, key in keys:
        if previous is not None:
            if key == previous and strict:
                findings.append(Finding(rel, number, "duplicate"))
            elif key < previous:
                findings.append(Finding(rel, number, "order"))
        previous = key


def _unique(keys: list[tuple[int, Any]], rel: str, findings: list[Finding]) -> None:
    seen: set[Any] = set()
    for number, key in keys:
        if key in seen:
            findings.append(Finding(rel, number, "duplicate"))
        seen.add(key)


# --- the checks ---------------------------------------------------------------


def check_category_keys(root: Path, today: date) -> list[Finding]:
    rel = "keys/category_keys.csv"
    findings: list[Finding] = []
    rows = _table(root, rel, KEYS_HEADER, findings)
    if rows is None:
        return findings
    for number, cells in rows:
        if re.fullmatch(r"[a-z0-9_]+", cells[0]) is None:
            findings.append(Finding(rel, number, "row"))
    _order([(n, c[0]) for n, c in rows], rel, findings)
    return findings


def check_merchants(root: Path, today: date) -> list[Finding]:
    csv_rel = "merchants/merchants.csv"
    toml_rel = "merchants/merchants.toml"
    findings: list[Finding] = []
    rows = _table(root, csv_rel, MERCHANT_COLUMNS, findings, quoted=True)
    manifest_text = read_text(root, toml_rel)
    if manifest_text is None:
        findings.append(Finding(toml_rel, 0, "missing"))
        return findings
    try:
        manifest = tomllib.loads(manifest_text)
    except tomllib.TOMLDecodeError:
        return [*findings, Finding(toml_rel, 0, "manifest")]
    version = manifest.get("version")
    digest = manifest.get("sha256")
    if (
        manifest.get("schema") != 1
        or not isinstance(version, str)
        or _VERSION.fullmatch(version) is None
        or not isinstance(digest, str)
        or _SHA.fullmatch(digest) is None
    ):
        findings.append(Finding(toml_rel, 0, "manifest"))
    if rows is None:
        return findings
    data = (root / csv_rel).read_bytes()
    if len(data) > 2 * 1024 * 1024 or len(rows) > 5000:
        findings.append(Finding(csv_rel, 0, "size"))
    if isinstance(digest, str) and hashlib.sha256(data).hexdigest() != digest:
        findings.append(Finding(csv_rel, 0, "checksum"))
    for name, expected in (("rows", len(rows)), ("bytes", len(data))):
        if name in manifest and manifest[name] != expected:
            findings.append(Finding(toml_rel, 0, "checksum"))
    keys = read_keys(root)
    numbers: list[tuple[int, Any]] = []
    for number, cells in rows:
        if re.fullmatch(r"m\d{1,8}", cells[0]) is None:
            findings.append(Finding(csv_rel, number, "row"))
            continue
        numbers.append((number, int(cells[0][1:])))
        if cells[3] == "":
            findings.append(Finding(csv_rel, number, "row"))
        if keys is not None and cells[12] not in keys:
            findings.append(Finding(csv_rel, number, "unknown_key"))
    _order(numbers, csv_rel, findings)
    return findings


_MODEL_TEXT = ("name", "file_name", "address", "license", "sha256")


def check_models(root: Path, today: date) -> list[Finding]:
    rel = "models/models.toml"
    text = read_text(root, rel)
    if text is None:
        return [Finding(rel, 0, "missing")]
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return [Finding(rel, 0, "row")]
    findings: list[Finding] = []
    if data.get("format") != 1:
        return [Finding(rel, 0, "header")]
    entries = data.get("model", [])
    if not isinstance(entries, list):
        return [Finding(rel, 0, "row")]
    if len(entries) > 20:
        findings.append(Finding(rel, 0, "size"))
    shas: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            findings.append(Finding(rel, 0, "row"))
            continue
        bad = any(
            not isinstance(item.get(key), str) or item.get(key) == ""
            for key in _MODEL_TEXT
        )
        size = item.get("size")
        bad = bad or not isinstance(size, int) or isinstance(size, bool) or size < 1
        if not bad:
            bad = not item["address"].startswith("https://") or not _SHA.fullmatch(
                item["sha256"]
            )
        if bad:
            findings.append(Finding(rel, 0, "row"))
            continue
        if item["sha256"] in shas:
            findings.append(Finding(rel, 0, "duplicate"))
        shas.add(item["sha256"])
    return findings


def check_mcc(root: Path, today: date) -> list[Finding]:
    rel = "codes/mcc.csv"
    findings: list[Finding] = []
    rows = _table(root, rel, CODE_HEADER, findings, quoted=True)
    if rows is None:
        return findings
    keys = read_keys(root)
    covered: set[tuple[int, str]] = set()
    for number, cells in rows:
        scheme, code, direction, key, _ = cells
        if (
            scheme != "mcc"
            or re.fullmatch(r"[0-9]{4}(-[0-9]{4})?", code) is None
            or direction not in ("credit", "debit", "any")
            or ("-" in code and code[:4] > code[5:])
        ):
            findings.append(Finding(rel, number, "row"))
            continue
        low, _, high = code.partition("-")
        span = [(n, direction) for n in range(int(low), int(high or low) + 1)]
        if any(item in covered for item in span):
            findings.append(Finding(rel, number, "duplicate"))
        covered.update(span)
        if keys is not None and key not in keys:
            findings.append(Finding(rel, number, "unknown_key"))
    _order([(n, c[1]) for n, c in rows], rel, findings, strict=False)
    return findings


def check_bank_codes(root: Path, today: date) -> list[Finding]:
    rel = "codes/iso20022.csv"
    findings: list[Finding] = []
    rows = _table(root, rel, CODE_HEADER, findings, quoted=True)
    if rows is None:
        return findings
    keys = read_keys(root)
    seen: list[tuple[int, Any]] = []
    for number, cells in rows:
        scheme, code, direction, key, _ = cells
        if (
            scheme not in BANK_CODE_SCHEMES
            or code == ""
            or direction not in ("credit", "debit", "any")
        ):
            findings.append(Finding(rel, number, "row"))
            continue
        if keys is not None and key not in keys:
            findings.append(Finding(rel, number, "unknown_key"))
        seen.append((number, (scheme, code, direction)))
    _unique(seen, rel, findings)
    _order([(n, (k[0], k[1])) for n, k in seen], rel, findings, strict=False)
    return findings


def check_countries(root: Path, today: date) -> list[Finding]:
    rel = "codes/countries.csv"
    findings: list[Finding] = []
    rows = _table(root, rel, COUNTRIES_HEADER, findings, quoted=True)
    if rows is None:
        return findings
    for number, (country, region, name) in rows:
        if (
            re.fullmatch(r"[A-Z]{2}", country) is None
            or region not in REGION_LABELS
            or region in ("world", "emerging_markets")
            or not 1 <= len(name) <= 60
        ):
            findings.append(Finding(rel, number, "row"))
    _order([(n, c[0]) for n, c in rows], rel, findings)
    return findings


class SecurityRow(NamedTuple):
    isin: str
    wkn: str
    name: str
    asset_class: str
    prices: str
    region: str
    symbol: str
    currency: str
    found: str


def read_securities(root: Path) -> dict[str, SecurityRow]:
    """isin -> the nine cells of ``securities/securities.csv``; tolerant, bad rows are skipped."""
    found: dict[str, SecurityRow] = {}
    sink: list[Finding] = []
    for _, cells in (
        _table(root, SECURITIES_PATH, SECURITIES_HEADER, sink, quoted=True) or []
    ):
        found.setdefault(cells[0], SecurityRow(*cells))
    return found


def read_universe(root: Path) -> dict[str, tuple[str, str, str, str]]:
    """isin -> (wkn, name, asset_class, prices)."""
    return {
        isin: (r.wkn, r.name, r.asset_class, r.prices)
        for isin, r in read_securities(root).items()
    }


def read_symbols(root: Path) -> dict[str, tuple[str, str]]:
    """isin -> (symbol, currency) for every row with a real symbol (not empty, not ``none``)."""
    return {
        isin: (r.symbol, r.currency)
        for isin, r in read_securities(root).items()
        if r.symbol not in ("", NO_SYMBOL)
    }


def check_securities(root: Path, today: date) -> list[Finding]:
    findings: list[Finding] = []
    rel = SECURITIES_PATH
    rows = _table(root, rel, SECURITIES_HEADER, findings, quoted=True)
    if rows is not None:
        for number, cells in rows:
            isin, wkn, name, asset_class, prices, region, symbol, currency, found = (
                cells
            )
            real = symbol not in ("", NO_SYMBOL)
            if (
                not is_isin(isin)
                or re.fullmatch(r"([A-Z0-9]{6})?", wkn) is None
                or not 1 <= len(name) <= 80
                or asset_class not in ASSET_CLASSES
                or prices not in ("0", "1")
                or (real and re.fullmatch(SYMBOL_PATTERN, symbol) is None)
                or (real and re.fullmatch(r"[A-Z]{3}", currency) is None)
                or (real and found != "" and valid_day(found) is None)
                or (not real and (currency or found))
            ):
                findings.append(Finding(rel, number, "row"))
            elif region and region not in REGION_LABELS:
                findings.append(Finding(rel, number, "unknown_key"))
        _order([(n, c[0]) for n, c in rows], rel, findings)
    for old in OLD_SECURITIES_PATHS:  # the three files of schema 1 beside the new one
        if (root / old).exists():
            findings.append(Finding(OLD_SECURITIES_PATHS[0], 0, "row"))
            break
    return findings


def _rate_rows(root: Path) -> list[tuple[str, str, str]]:
    sink: list[Finding] = []
    rows = _table(root, "fx/ecb_rates.csv", RATES_HEADER, sink) or []
    return [(c[0], c[1], c[2]) for _, c in rows]


def build_rate_index(root: Path) -> str:
    groups: dict[str, list[str]] = {}
    for day, currency, rate in _rate_rows(root):
        groups.setdefault(currency, []).append(f"{day},{currency},{rate}")
    out = [RATE_INDEX_HEADER]
    for currency in sorted(groups):
        lines = groups[currency]
        first = lines[0].split(",")[0]
        last = lines[-1].split(",")[0]
        out.append(f"{currency},{first},{last},{len(lines)},{entry_sha(lines)}")
    return "\n".join(out) + "\n"


def build_rate_recent(root: Path) -> str:
    rows = _rate_rows(root)
    out = [RATE_RECENT_HEADER]
    if rows:
        newest = max(day for day, _, _ in rows)
        newest_day = valid_day(newest)
        if newest_day is not None:
            limit = (newest_day - timedelta(days=RECENT_DAYS)).isoformat()
            out.extend(f"{d},{c},{r}" for d, c, r in rows if d >= limit)
    return "\n".join(out) + "\n"


def check_rates(root: Path, today: date) -> list[Finding]:
    findings: list[Finding] = []
    rel = "fx/ecb_rates.csv"
    rows = _table(root, rel, RATES_HEADER, findings)
    if rows is not None:
        keys: list[tuple[int, Any]] = []
        for number, (day, currency, rate) in rows:
            parsed = valid_day(day)
            if (
                parsed is None
                or parsed < RATES_FLOOR
                or parsed > today
                or re.fullmatch(r"[A-Z]{3}", currency) is None
                or currency == "EUR"
                or _NUMBER.fullmatch(rate) is None
                or Decimal(rate) <= 0
            ):
                findings.append(Finding(rel, number, "row"))
            else:
                keys.append((number, (currency, day)))
        _order(keys, rel, findings)
    for rel, text, code, header in (
        ("fx/index.csv", build_rate_index(root), "stale_index", RATE_INDEX_HEADER),
        ("fx/recent.csv", build_rate_recent(root), "stale_recent", RATE_RECENT_HEADER),
    ):
        findings.extend(_built(root, rel, text, code, header))
    return findings


def _built(
    root: Path, rel: str, text: str, code: str, header: str | None = None
) -> list[Finding]:
    current = read_text(root, rel)
    if current is None:
        return [Finding(rel, 0, "missing")]
    if current == text:
        return []
    if header is not None and current.split("\n", 1)[0] != header:
        return [Finding(rel, 1, "header")]
    return [Finding(rel, 0, code)]


def _price_lines(root: Path) -> dict[str, list[tuple[str, list[str]]]]:
    """class -> [(raw line, cells)] for rows of four cells; tolerant."""
    result: dict[str, list[tuple[str, list[str]]]] = {}
    for name in ASSET_CLASSES:
        text = read_text(root, f"prices/{name}.csv") or ""
        rows: list[tuple[str, list[str]]] = []
        for line in text.split("\n")[1:]:
            cells = line.split(",")
            if len(cells) == 4:
                rows.append((line, cells))
        result[name] = rows
    return result


def build_price_index(root: Path) -> str:
    universe = read_universe(root)
    out: list[tuple[str, str]] = []
    for name, rows in _price_lines(root).items():
        groups: dict[str, list[tuple[str, list[str]]]] = {}
        for line, cells in rows:
            groups.setdefault(cells[1], []).append((line, cells))
        for isin, items in groups.items():
            wkn = universe.get(isin, ("", "", "", ""))[0]
            lines = [line for line, _ in items]
            first, last = items[0][1][0], items[-1][1][0]
            currency = items[0][1][3]
            out.append(
                (
                    isin,
                    f"{isin},{wkn},{name},{currency},{first},{last},"
                    f"{len(lines)},{entry_sha(lines)}",
                )
            )
    return "\n".join([PRICE_INDEX_HEADER, *(line for _, line in sorted(out))]) + "\n"


def build_price_recent(root: Path) -> str:
    rows = [cells for items in _price_lines(root).values() for _, cells in items]
    out = [PRICES_HEADER]
    if rows:
        newest = valid_day(max(cells[0] for cells in rows))
        if newest is not None:
            limit = (newest - timedelta(days=RECENT_DAYS)).isoformat()
            kept = sorted(
                (cells for cells in rows if cells[0] >= limit),
                key=lambda cells: (cells[1], cells[0]),
            )
            out.extend(",".join(cells) for cells in kept)
    return "\n".join(out) + "\n"


def build_wide(root: Path) -> str:
    universe = read_universe(root)
    closes: dict[str, dict[str, str]] = {}
    for items in _price_lines(root).values():
        for _, cells in items:
            closes.setdefault(cells[1], {})[cells[0]] = cells[2]
    isins = sorted(closes)
    days = sorted({day for per in closes.values() for day in per})
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["date", *isins])
    writer.writerow(["name", *(universe.get(i, ("", "", "", ""))[1] for i in isins)])
    for day in days:
        writer.writerow([day, *(closes[i].get(day, "") for i in isins)])
    return buffer.getvalue()


def check_prices(root: Path, today: date) -> list[Finding]:
    findings: list[Finding] = []
    universe = read_universe(root)
    for name in ASSET_CLASSES:
        rel = f"prices/{name}.csv"
        rows = _table(root, rel, PRICES_HEADER, findings)
        if rows is None:
            continue
        currencies: dict[str, str] = {}
        keys: list[tuple[int, Any]] = []
        for number, (day, isin, close, currency) in rows:
            parsed = valid_day(day)
            if (
                parsed is None
                or parsed < PRICES_FLOOR
                or parsed > today
                or _NUMBER.fullmatch(close) is None
                or Decimal(close) <= 0
                or re.fullmatch(r"[A-Z]{3}", currency) is None
                or currencies.setdefault(isin, currency) != currency
            ):
                findings.append(Finding(rel, number, "row"))
                continue
            if universe.get(isin, ("", "", "", ""))[2] != name:
                findings.append(Finding(rel, number, "unknown_key"))
                continue
            keys.append((number, (isin, day)))
        _order(keys, rel, findings)
    for rel, text, code, header in (
        (
            "prices/index.csv",
            build_price_index(root),
            "stale_index",
            PRICE_INDEX_HEADER,
        ),
        ("prices/recent.csv", build_price_recent(root), "stale_recent", PRICES_HEADER),
    ):
        findings.extend(_built(root, rel, text, code, header))
    findings.extend(
        _built(root, "view/closes_wide.csv", build_wide(root), "stale_view")
    )
    return findings


def _package_sha(package: dict[str, object]) -> str:
    body = json.dumps(
        {
            "definitions": package.get("definitions"),
            "manifest": package.get("manifest"),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _packages(root: Path) -> list[tuple[str, Path]]:
    base = root / "templates" / "packages"
    if not base.is_dir():
        return []
    return [
        (folder.name, folder / "package.json")
        for folder in sorted(base.iterdir())
        if (folder / "package.json").is_file()
    ]


def _load_package(path: Path) -> dict[str, object] | None:
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except ValueError, OSError:
        return None
    return data if isinstance(data, dict) else None


def _package_ok(folder: str, package: dict[str, object]) -> bool:
    manifest = package.get("manifest")
    return (
        set(package) == set(PACKAGE_TOP_KEYS)
        and package.get("format") == PACKAGE_FORMAT
        and package.get("format_version") == PACKAGE_FORMAT_VERSION
        and isinstance(manifest, dict)
        and manifest.get("id") == folder
        and manifest.get("license") == "CC0-1.0"
        and package.get("package_sha256") == _package_sha(package)
    )


def build_catalog(root: Path) -> str:
    packages: list[dict[str, object]] = []
    for folder, path in _packages(root):
        package = _load_package(path)
        if package is not None and _package_ok(folder, package):
            packages.append(package)

    def by_id(package: dict[str, object]) -> str:
        manifest = package["manifest"]
        return str(manifest["id"]) if isinstance(manifest, dict) else ""

    packages.sort(key=by_id)
    body = {"format": CATALOG_FORMAT, "format_version": 1, "packages": packages}
    return (
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    )


def check_templates(root: Path, today: date) -> list[Finding]:
    findings: list[Finding] = []
    packages = _packages(root)
    if len(packages) > 200:
        findings.append(Finding("templates/packages", 0, "size"))
    for folder, path in packages:
        rel = f"templates/packages/{folder}/package.json"
        if path.stat().st_size > 524_288:
            findings.append(Finding(rel, 0, "size"))
            continue
        package = _load_package(path)
        if package is None or not _package_ok(folder, package):
            findings.append(Finding(rel, 0, "row"))
    catalog = root / "templates" / "catalog.json"
    if catalog.is_file() and catalog.stat().st_size > 4_194_304:
        findings.append(Finding("templates/catalog.json", 0, "size"))
    findings.extend(
        _built(root, "templates/catalog.json", build_catalog(root), "stale_catalog")
    )
    return findings


def check_application(root: Path, today: date) -> list[Finding]:
    rel = "release/latest.toml"
    path = root / rel
    if not path.is_file():
        return [Finding(rel, 0, "missing")]
    if path.stat().st_size > 200:
        return [Finding(rel, 0, "size")]
    try:
        data = tomllib.loads(path.read_bytes().decode("utf-8"))
    except tomllib.TOMLDecodeError, UnicodeDecodeError:
        return [Finding(rel, 0, "row")]
    version = data.get("version")
    when = data.get("date")
    day = valid_day(when) if isinstance(when, str) else None
    if (
        set(data) != {"format", "version", "date"}
        or type(data.get("format")) is not int
        or data["format"] != 1
        or not isinstance(version, str)
        or re.fullmatch(APP_VERSION_PATTERN, version) is None
        or day is None
        or day > today
    ):
        return [Finding(rel, 0, "row")]
    return []


def _iban_ok(compact: str) -> bool:
    moved = compact[4:] + compact[:4]
    return int("".join(str(int(char, 36)) for char in moved)) % 97 == 1


def _data_files(root: Path) -> Iterator[Path]:
    for folder in (
        "merchants",
        "models",
        "codes",
        "securities",
        "fx",
        "prices",
        "templates",
        "keys",
        "release",
        "proposals",
        "view",
    ):
        base = root / folder
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    yield path


def check_personal(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _data_files(root):
        rel = path.relative_to(root).as_posix()
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.split("\n"), start=1):
            if any(_iban_ok(m.group(0)) for m in _IBAN.finditer(line.upper())):
                findings.append(Finding(rel, number, "iban"))
            if "@" in line and _EMAIL.search(line):
                findings.append(Finding(rel, number, "email"))
    return findings


def list_files(root: Path, spec: ListSpec) -> list[str]:
    paths = list(spec.paths)
    if spec.id == "templates":
        paths.extend(
            f"templates/packages/{folder}/package.json" for folder, _ in _packages(root)
        )
    return sorted(paths)


def check_sizes(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for spec in active_lists(root):
        for rel in list_files(root, spec):
            path = root / rel
            if path.is_file() and path.stat().st_size > MAX_FILE_BYTES:
                findings.append(Finding(rel, 0, "size"))
    return findings


def check_manifest(root: Path) -> list[Finding]:
    rel = "manifest.toml"
    text = read_text(root, rel)
    if text is None:
        return [Finding(rel, 0, "missing")]
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return [Finding(rel, 0, "manifest")]
    entries = data.get("list")
    public = is_public(root)
    if public:
        if set(data) != set(PUBLIC_MANIFEST_KEYS) or data.get("format") != 2:
            return [Finding(rel, 0, "manifest")]
        if (
            not isinstance(data.get("repository"), str)
            or type(data.get("sequence")) is not int
            or data["sequence"] < 1
            or not isinstance(data.get("issued"), str)
        ):
            return [Finding(rel, 0, "manifest")]
    elif data.get("format") != 1:
        return [Finding(rel, 0, "manifest")]
    if not isinstance(entries, list):
        return [Finding(rel, 0, "manifest")]
    specs = active_lists(root)
    findings: list[Finding] = []
    if [e.get("id") for e in entries if isinstance(e, dict)] != [s.id for s in specs]:
        return [Finding(rel, 0, "manifest")]
    for entry, spec in zip(entries, specs, strict=True):
        files = entry.get("file")
        wanted = list_files(root, spec)
        if (
            entry.get("schema") != spec.schema
            or not isinstance(entry.get("version"), str)
            or not isinstance(files, list)
            or [f.get("path") for f in files if isinstance(f, dict)]
            != [p for p in wanted if (root / p).is_file()]
        ):
            findings.append(Finding(rel, 0, "manifest"))
            continue
        for item in files:
            path = root / item["path"]
            if (
                item.get("sha256") != file_sha(path)
                or item.get("bytes") != path.stat().st_size
            ):
                findings.append(Finding(item["path"], 0, "checksum"))
    return findings


def check_all(root: Path, today: date, *, with_manifest: bool = True) -> list[Finding]:
    findings: list[Finding] = []
    checks = [
        check_category_keys,
        check_merchants,
        check_models,
        check_mcc,
        check_bank_codes,
        check_countries,
        check_securities,
        check_rates,
        check_prices,
        check_templates,
        check_application,
    ]
    if is_public(root):  # spec 0162: no keys, securities or prices in the public folder
        checks = [
            c
            for c in checks
            if c not in (check_category_keys, check_securities, check_prices)
        ]
    for check in checks:
        findings.extend(check(root, today))
    findings.extend(check_sizes(root))
    findings.extend(check_personal(root))
    if with_manifest:
        findings.extend(check_manifest(root))
    return sorted(set(findings), key=lambda f: (f.path, f.line, f.code))


def freshness(root: Path, today: date) -> list[Finding]:
    findings: list[Finding] = []
    limit = (today - timedelta(days=FRESH_DAYS)).isoformat()
    usd = [d for d, c, _ in _rate_rows(root) if c == "USD"]
    if not usd or max(usd) < limit:
        findings.append(Finding("fx/ecb_rates.csv", 0, "stale"))
    if is_public(root):
        return findings
    symbols = read_symbols(root)
    lines = _price_lines(root)
    for isin, (_, _, asset_class, prices) in sorted(read_universe(root).items()):
        if prices != "1" or isin not in symbols:
            continue
        days = [c[0] for _, c in lines.get(asset_class, []) if c[1] == isin]
        if not days or max(days) < limit:
            findings.append(Finding(f"prices/{asset_class}.csv", 0, "stale"))
    return findings


# --- the manifest -------------------------------------------------------------


def _old_manifest(old: str | None) -> dict[str, tuple[str, dict[str, str]]]:
    if old is None:
        return {}
    try:
        data = tomllib.loads(old)
    except tomllib.TOMLDecodeError:
        return {}
    result: dict[str, tuple[str, dict[str, str]]] = {}
    for entry in data.get("list", []):
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            files = {
                str(f.get("path")): str(f.get("sha256"))
                for f in entry.get("file", [])
                if isinstance(f, dict)
            }
            result[entry["id"]] = (str(entry.get("version")), files)
    return result


def _body_without_sequence(text: str | None) -> str | None:
    """A manifest text without its ``sequence`` and ``issued`` lines, to see a real change."""
    if text is None:
        return None
    return "\n".join(
        line
        for line in text.split("\n")
        if not line.startswith(("sequence = ", "issued = "))
    )


def build_manifest_text(
    root: Path,
    today: date,
    old: str | None,
    *,
    repository: str | None = None,
    now: datetime | None = None,
    first: bool = False,
) -> str:
    """The manifest. Format 1 in the private folder; in the public folder (``is_public``)
    format 2 with ``repository``, a ``sequence`` raised on a change and ``issued`` (spec 0162)."""
    public = is_public(root)
    previous = _old_manifest(old)
    head = ["format = 1"]
    if public:
        assert repository is not None  # noqa: S101 - the caller refuses first
        head = [
            "format = 2",
            f'repository = "{repository}"',
            "sequence = 0",
            'issued = ""',
        ]
    out = list(head)
    for spec in active_lists(root):
        files = [p for p in list_files(root, spec) if (root / p).is_file()]
        prints = {p: file_sha(root / p) for p in files}
        if spec.id == "merchants":
            parsed = tomllib.loads(read_text(root, "merchants/merchants.toml") or "")
            version = str(parsed.get("version", today.isoformat()))
        elif spec.id in previous and previous[spec.id][1] == prints:
            version = previous[spec.id][0]
        else:
            version = today.isoformat()
            if spec.id in previous:
                kept = previous[spec.id][0]
                if kept == version:
                    version = f"{version}.1"
                elif kept.startswith(f"{version}."):
                    number = int(kept.rsplit(".", 1)[1]) + 1
                    version = f"{today.isoformat()}.{number}"
        out.extend(["", "[[list]]", f'id = "{spec.id}"', f"schema = {spec.schema}"])
        out.append(f'version = "{version}"')
        for path in files:
            out.extend(
                [
                    "",
                    "[[list.file]]",
                    f'path = "{path}"',
                    f'sha256 = "{prints[path]}"',
                    f"bytes = {(root / path).stat().st_size}",
                ]
            )
    text = "\n".join(out) + "\n"
    if not public:
        return text
    return _with_sequence(text, old, now or datetime.now(UTC), first=first)


def _with_sequence(text: str, old: str | None, now: datetime, *, first: bool) -> str:
    """Put ``sequence`` and ``issued`` into a public manifest: raised and stamped when the
    text changed, else exactly the old ones; 1 for the first manifest."""
    sequence, issued = 1, now.strftime("%Y-%m-%dT%H:%M:%SZ")
    if old is not None and not first:
        try:
            before = tomllib.loads(old)
            old_sequence = before["sequence"]
            old_issued = before["issued"]
        except tomllib.TOMLDecodeError, KeyError:
            old_sequence = None
            old_issued = None
        if type(old_sequence) is int and isinstance(old_issued, str):
            if _body_without_sequence(old) == _body_without_sequence(
                text.replace("sequence = 0", f"sequence = {old_sequence}").replace(
                    'issued = ""', f'issued = "{old_issued}"'
                )
            ):
                sequence, issued = old_sequence, old_issued
            else:
                sequence = old_sequence + 1
    return text.replace("sequence = 0", f"sequence = {sequence}", 1).replace(
        'issued = ""', f'issued = "{issued}"', 1
    )


def build_all_views(root: Path) -> list[str]:
    changed: list[str] = []
    builders = {
        "prices/index.csv": build_price_index,
        "prices/recent.csv": build_price_recent,
        "fx/index.csv": build_rate_index,
        "fx/recent.csv": build_rate_recent,
        "view/closes_wide.csv": build_wide,
        "templates/catalog.json": build_catalog,
    }
    if is_public(root):  # no prices and no wide view in the public folder (spec 0162)
        builders = {
            rel: build
            for rel, build in builders.items()
            if rel in ("fx/index.csv", "fx/recent.csv", "templates/catalog.json")
        }
    for rel, build in builders.items():
        if write_if_changed(root / rel, build(root)):
            changed.append(rel)
    return changed


# --- shared command line --------------------------------------------------------


def default_root() -> Path:
    return Path(__file__).resolve().parent.parent


def utc_today() -> date:
    from datetime import UTC, datetime

    return datetime.now(UTC).date()
