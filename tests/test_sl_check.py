from pathlib import Path

import sharedlists
from sl_tree import ISIN_ETF, TODAY, make_tree, put


def codes(root: Path) -> set[str]:
    return {f.code for f in sharedlists.check_all(root, TODAY)}


def test_a_good_tree_has_no_finding(tmp_path: Path) -> None:
    make_tree(tmp_path)
    assert sharedlists.check_all(tmp_path, TODAY) == []
    assert [spec.id for spec in sharedlists.LISTS][:3] == ["merchants", "models", "mcc"]
    assert len(sharedlists.LISTS) == 18


def test_is_isin_checks_the_digit() -> None:
    assert sharedlists.is_isin(ISIN_ETF)
    assert not sharedlists.is_isin("US0378331006")
    assert not sharedlists.is_isin("us0378331005")


def test_number_forms() -> None:
    from decimal import Decimal

    assert sharedlists.number_text(Decimal("100")) == "100"
    assert sharedlists.close_text(12.50) == "12.5"
    assert sharedlists.close_text(0.0) is None
    assert sharedlists.close_text(float("nan")) is None
    assert sharedlists.rate_text("1.0850") == "1.085"
    assert sharedlists.rate_text("N/A") is None


def test_a_missing_file_and_a_wrong_header(tmp_path: Path) -> None:
    make_tree(tmp_path)
    (tmp_path / "codes" / "mcc.csv").unlink()
    assert "missing" in codes(tmp_path)
    put(tmp_path, "codes/mcc.csv", "wrong\n")
    assert "header" in codes(tmp_path)


def test_unknown_key_duplicate_and_order(tmp_path: Path) -> None:
    make_tree(tmp_path)
    put(
        tmp_path,
        "codes/mcc.csv",
        f"{sharedlists.CODE_HEADER}\nmcc,5411,any,nope,x\n",
    )
    assert "unknown_key" in codes(tmp_path)
    put(
        tmp_path,
        "codes/mcc.csv",
        f"{sharedlists.CODE_HEADER}\nmcc,5411,any,salary,x\nmcc,5411,any,salary,x\n",
    )
    assert "duplicate" in codes(tmp_path)
    put(
        tmp_path,
        "codes/mcc.csv",
        f"{sharedlists.CODE_HEADER}\nmcc,5812,any,salary,x\nmcc,5411,any,salary,x\n",
    )
    assert "order" in codes(tmp_path)


def test_row_rules(tmp_path: Path) -> None:
    make_tree(tmp_path)
    put(tmp_path, "codes/countries.csv", "country,region,name\nDE,world,Germany\n")
    assert "row" in codes(tmp_path)
    put(tmp_path, "codes/countries.csv", "country,region,name\nDE,germany,=Germany\n")
    assert "row" in codes(tmp_path)


def test_regions_symbols_and_the_old_files(tmp_path: Path) -> None:
    make_tree(tmp_path)
    head = sharedlists.SECURITIES_HEADER

    def found(rows: str) -> set[str]:
        put(tmp_path, "securities/securities.csv", f"{head}\n{rows}")
        return {
            f.code
            for f in sharedlists.check_all(tmp_path, TODAY)
            if f.path.startswith("securities/") and f.code != "checksum"
        }

    assert "unknown_key" in found(f"{ISIN_ETF},,World ETF,etf,1,mars,,,\n")
    assert "duplicate" in found(
        f"{ISIN_ETF},,World ETF,etf,1,,,,\n{ISIN_ETF},,World ETF,etf,1,,,,\n"
    )
    assert "row" in found(f"{ISIN_ETF},,World ETF,etf,1,,IWDA.AS,,\n")  # no currency
    assert "row" in found(f"{ISIN_ETF},,World ETF,etf,1,,none,EUR,\n")  # none has none
    assert "row" in found(f"{ISIN_ETF},,World ETF,etf,1,,bad symbol,EUR,\n")
    assert found(f'{ISIN_ETF},,"World, ETF",etf,1,world,none,,\n') == set()
    assert found(f"{ISIN_ETF},,World ETF,etf,1,,,,\n") == set()
    put(tmp_path, "securities/universe.csv", "isin,wkn,name,asset_class,prices\n")
    assert "row" in codes(tmp_path)


def test_stale_built_files(tmp_path: Path) -> None:
    make_tree(tmp_path)
    path = tmp_path / "prices" / "etf.csv"
    path.write_text(path.read_text().replace("100.5", "100.6"))
    assert {"stale_index", "stale_recent", "stale_view"} <= codes(tmp_path)
    make_tree(tmp_path / "again")
    put(tmp_path / "again", "templates/catalog.json", "{}\n")
    assert "stale_catalog" in codes(tmp_path / "again")


def test_rate_rules(tmp_path: Path) -> None:
    make_tree(tmp_path)
    put(tmp_path, "fx/ecb_rates.csv", "date,currency,rate\n1999-01-04,USD,1.1\n")
    assert "row" in codes(tmp_path)
    put(tmp_path, "fx/ecb_rates.csv", "date,currency,rate\n2026-10-01,USD,1.10\n")
    assert "row" in codes(tmp_path)


def test_application_file(tmp_path: Path) -> None:
    make_tree(tmp_path)
    for text in (
        'format = 1\nversion = "0.19.0"\ndate = "2026-12-02"\nextra = 1\n',
        'format = 1\nversion = "1.0"\ndate = "2026-12-02"\n',
        'format = 1\nversion = "0.19.0"\ndate = 2026-12-02\n',
        'format = 1\nversion = "0.19.0"\ndate = "2026-12-03"\n',
        "format = 1\n"
        + 'version = "0.19.0"\n'
        + 'date = "2026-12-02"\n'
        + "#" * 200
        + "\n",
    ):
        put(tmp_path, "release/latest.toml", text)
        assert {f.path for f in sharedlists.check_application(tmp_path, TODAY)} == {
            "release/latest.toml"
        }


def test_personal_data(tmp_path: Path) -> None:
    make_tree(tmp_path)
    put(
        tmp_path,
        "keys/category_keys.csv",
        "category_key\ngroceries_drugstore\nrestaurants_cafes\nsalary\n",
    )
    iban = (
        "DE89" + "37040044" + "0532013000"
    )  # an invented number; a written one would trip the scan
    put(
        tmp_path,
        "proposals/merchants/CHANGES.md",
        iban + "\n" + "someone@" + "real.test\n",
    )
    assert {"iban", "email"} <= codes(tmp_path)


def test_size_limit(tmp_path: Path) -> None:
    make_tree(tmp_path)
    path = tmp_path / "prices" / "bond.csv"
    with path.open("ab") as handle:
        handle.truncate(8_388_609)
    assert [f.code for f in sharedlists.check_sizes(tmp_path)] == ["size"]


def test_freshness(tmp_path: Path) -> None:
    make_tree(tmp_path)
    assert sharedlists.freshness(tmp_path, TODAY) == []
    late = TODAY.replace(month=12, day=30)
    assert {f.code for f in sharedlists.freshness(tmp_path, late)} == {"stale"}


def test_a_reversed_range_and_a_code_a_range_covers(tmp_path: Path) -> None:
    make_tree(tmp_path)
    head = sharedlists.CODE_HEADER

    def found(rows: str) -> set[str]:
        put(tmp_path, "codes/mcc.csv", f"{head}\n{rows}")
        return codes(tmp_path)

    assert "row" in found("mcc,3299-3000,any,salary,x\n")
    assert "duplicate" in found("mcc,3000-3299,any,salary,x\nmcc,3100,any,salary,x\n")
    assert found("mcc,3000-3299,credit,salary,x\nmcc,3100,debit,salary,x\n") <= {
        "checksum"
    }
