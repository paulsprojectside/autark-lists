from datetime import date
from pathlib import Path

import build_manifest
import check_lists
import sharedlists
from sl_tree import ISIN_ETF, ISIN_STOCK, TODAY, make_tree, put, write_package


def test_the_manifest_names_all_lists_and_checks(tmp_path: Path) -> None:
    make_tree(tmp_path)
    text = (tmp_path / "manifest.toml").read_text()
    assert text.count("[[list]]\n") == 18
    assert text.startswith('format = 1\n\n[[list]]\nid = "merchants"')
    assert sharedlists.check_manifest(tmp_path) == []
    assert check_lists.main(["--root", str(tmp_path), "--today", "2026-12-02"]) == 0


def test_a_second_run_changes_no_byte(tmp_path: Path) -> None:
    make_tree(tmp_path)
    before = (tmp_path / "manifest.toml").read_bytes()
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-02"]) == 0
    assert (tmp_path / "manifest.toml").read_bytes() == before
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-09"]) == 0
    assert (tmp_path / "manifest.toml").read_bytes() == before


def versions(root: Path) -> dict[str, str]:
    import tomllib

    data = tomllib.loads((root / "manifest.toml").read_text())
    return {e["id"]: e["version"] for e in data["list"]}


def test_only_the_changed_list_gets_a_new_version(tmp_path: Path) -> None:
    make_tree(tmp_path)
    put(
        tmp_path, "codes/mcc.csv", f"{sharedlists.CODE_HEADER}\nmcc,5411,any,salary,x\n"
    )
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-09"]) == 0
    found = versions(tmp_path)
    assert found["mcc"] == "2026-12-09"
    assert found["bank_codes"] == "2026-12-02"
    put(
        tmp_path,
        "codes/mcc.csv",
        f"{sharedlists.CODE_HEADER}\nmcc,5411,any,groceries_drugstore,x\n",
    )
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-09"]) == 0
    assert versions(tmp_path)["mcc"] == "2026-12-09.1"
    put(
        tmp_path,
        "codes/mcc.csv",
        f"{sharedlists.CODE_HEADER}\nmcc,5411,any,restaurants_cafes,x\n",
    )
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-09"]) == 0
    assert versions(tmp_path)["mcc"] == "2026-12-09.2"


def test_merchants_take_the_version_of_their_toml(tmp_path: Path) -> None:
    make_tree(tmp_path)
    assert versions(tmp_path)["merchants"] == "2026-11-27"


def test_a_failed_check_writes_nothing(tmp_path: Path) -> None:
    make_tree(tmp_path)
    before = (tmp_path / "manifest.toml").read_bytes()
    put(tmp_path, "codes/mcc.csv", "wrong\n")
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-09"]) == 1
    assert (tmp_path / "manifest.toml").read_bytes() == before
    assert any(f.code == "checksum" for f in sharedlists.check_manifest(tmp_path))


def test_the_manifest_lists_template_packages(tmp_path: Path) -> None:
    make_tree(tmp_path)
    write_package(tmp_path, "pkg1")
    sharedlists.build_all_views(tmp_path)
    assert sharedlists.check_all(tmp_path, TODAY, with_manifest=False) == []
    assert build_manifest.main(["--root", str(tmp_path), "--today", "2026-12-09"]) == 0
    assert (
        "templates/packages/pkg1/package.json"
        in (tmp_path / "manifest.toml").read_text()
    )


def test_views_recent_and_index(tmp_path: Path) -> None:
    make_tree(tmp_path)
    recent = (tmp_path / "prices" / "recent.csv").read_text().splitlines()
    assert recent == [
        sharedlists.PRICES_HEADER,
        f"2026-11-30,{ISIN_ETF},100.5,EUR",
        f"2026-11-30,{ISIN_STOCK},200,USD",
    ]
    index = (tmp_path / "prices" / "index.csv").read_text().splitlines()
    etf_lines = [f"2026-09-01,{ISIN_ETF},90,EUR", f"2026-11-30,{ISIN_ETF},100.5,EUR"]
    assert index[1] == (
        f"{ISIN_ETF},,etf,EUR,2026-09-01,2026-11-30,2,{sharedlists.entry_sha(etf_lines)}"
    )
    wide = (tmp_path / "view" / "closes_wide.csv").read_text().splitlines()
    assert wide[0] == f"date,{ISIN_ETF},{ISIN_STOCK}"
    assert wide[1] == "name,World ETF,Apple"
    assert wide[2] == "2026-09-01,90,"
    assert wide[3] == "2026-11-30,100.5,200"


def test_rate_recent_window(tmp_path: Path) -> None:
    make_tree(tmp_path)
    recent = (tmp_path / "fx" / "recent.csv").read_text().splitlines()
    assert recent == [
        "date,currency,rate",
        "2026-11-30,JPY,160.5",
        "2026-11-30,USD,1.05",
    ]
    assert (
        sharedlists.build_rate_index(tmp_path).splitlines()[0]
        == sharedlists.RATE_INDEX_HEADER
    )


def test_the_catalog_is_empty_without_packages_and_has_two_by_id(
    tmp_path: Path,
) -> None:
    make_tree(tmp_path)
    assert '"packages":[]' in (tmp_path / "templates" / "catalog.json").read_text()
    write_package(tmp_path, "b")
    write_package(tmp_path, "a")
    sharedlists.build_all_views(tmp_path)
    text = (tmp_path / "templates" / "catalog.json").read_text()
    assert text.index('"id":"a"') < text.index('"id":"b"')
    assert text.endswith("\n")


def test_a_folder_that_differs_from_the_id_is_a_row_finding(tmp_path: Path) -> None:
    make_tree(tmp_path)
    write_package(tmp_path, "a")
    (tmp_path / "templates/packages/a").rename(tmp_path / "templates/packages/c")
    sharedlists.build_all_views(tmp_path)
    found = sharedlists.check_templates(tmp_path, TODAY)
    assert [f.code for f in found] == ["row"]
    assert '"packages":[]' in (tmp_path / "templates" / "catalog.json").read_text()


def test_a_day_after_today_in_prices_is_a_row(tmp_path: Path) -> None:
    make_tree(tmp_path)
    assert sharedlists.check_prices(tmp_path, date(2026, 11, 1))
