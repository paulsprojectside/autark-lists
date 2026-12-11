"""The public mode of the list tools and the signing tool (spec 0162, AC-18, AC-19)."""

import base64
import hashlib
import re
import shutil
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

import build_manifest
import check_lists
import sharedlists
import sign_manifest
from sl_tree import TODAY, make_tree

REPOSITORY = "example-owner/example-lists"
KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
PUBLIC = KEY.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
KEY_ID = hashlib.sha256(PUBLIC).hexdigest()[:16]
PEM = KEY.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode(
    "ascii"
)


def make_public(root: Path) -> Path:
    make_tree(root, manifest=False)
    for name in ("securities", "prices", "keys", "view"):
        shutil.rmtree(root / name)
    (root / "list_keys.toml").write_text(
        f'[[key]]\nid = "{KEY_ID}"\npublic = "{base64.b64encode(PUBLIC).decode()}"\n'
        'added = "2026-12-01"\n',
        encoding="utf-8",
    )
    sharedlists.build_all_views(root)
    return root


def first(root: Path) -> None:
    assert (
        build_manifest.main(
            [
                "--root",
                str(root),
                "--today",
                "2026-12-02",
                "--repository",
                REPOSITORY,
                "--first",
            ]
        )
        == 0
    )


def test_the_public_folder_has_nine_lists_and_no_securities(tmp_path: Path) -> None:
    make_public(tmp_path)
    assert sharedlists.is_public(tmp_path)
    assert [s.id for s in sharedlists.active_lists(tmp_path)] == list(
        sharedlists.PUBLIC_LISTS
    )
    assert len(sharedlists.PUBLIC_LISTS) == 9
    assert sharedlists.check_all(tmp_path, TODAY, with_manifest=False) == []
    assert not (tmp_path / "prices").exists()
    assert not (tmp_path / "view").exists()


def test_the_first_manifest_is_format_2_with_sequence_1(tmp_path: Path) -> None:
    make_public(tmp_path)
    first(tmp_path)
    data = tomllib.loads((tmp_path / "manifest.toml").read_text())
    assert data["format"] == 2
    assert data["repository"] == REPOSITORY
    assert data["sequence"] == 1
    assert [e["id"] for e in data["list"]] == list(sharedlists.PUBLIC_LISTS)
    assert sharedlists.check_manifest(tmp_path) == []


def test_a_second_run_keeps_sequence_and_issued_a_change_raises_it(
    tmp_path: Path,
) -> None:
    make_public(tmp_path)
    first(tmp_path)
    before = (tmp_path / "manifest.toml").read_bytes()
    args = [
        "--root",
        str(tmp_path),
        "--today",
        "2026-12-09",
        "--repository",
        REPOSITORY,
    ]
    assert build_manifest.main(args) == 0
    assert (tmp_path / "manifest.toml").read_bytes() == before
    rates = tmp_path / "fx" / "ecb_rates.csv"
    rates.write_text(rates.read_text() + "2026-12-01,USD,1.06\n")
    sharedlists.build_all_views(tmp_path)
    assert build_manifest.main(args) == 0
    assert tomllib.loads((tmp_path / "manifest.toml").read_text())["sequence"] == 2


def test_the_manifest_tool_refuses(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # GitHub sets GITHUB_REPOSITORY in every run; without it the repository is unknown.
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    make_public(tmp_path)
    base = ["--root", str(tmp_path)]
    assert build_manifest.main(base) == 1
    assert capsys.readouterr().out.strip() == "repository_unknown"
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    assert build_manifest.main(base) == 1
    assert capsys.readouterr().out.strip() == "manifest_missing"
    monkeypatch.delenv("GITHUB_REPOSITORY")
    assert build_manifest.main([*base, "--repository", REPOSITORY]) == 1
    assert capsys.readouterr().out.strip() == "manifest_missing"
    first(tmp_path)
    capsys.readouterr()
    assert build_manifest.main([*base, "--repository", REPOSITORY, "--first"]) == 1
    assert capsys.readouterr().out.strip() == "manifest_exists"


def test_a_manifest_without_a_sequence_is_never_restarted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_public(tmp_path)
    first(tmp_path)
    (tmp_path / "manifest.toml").write_text("format = 1\n")
    before = (tmp_path / "manifest.toml").read_bytes()
    capsys.readouterr()
    args = ["--root", str(tmp_path), "--repository", REPOSITORY]
    assert build_manifest.main(args) == 1
    assert capsys.readouterr().out.strip() == "manifest_unreadable"
    assert (tmp_path / "manifest.toml").read_bytes() == before


def test_an_unsupported_key_algorithm_is_key_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_public(tmp_path)
    first(tmp_path)

    def refuse(*_: object, **__: object) -> None:
        raise UnsupportedAlgorithm("no")

    monkeypatch.setattr(sign_manifest, "load_pem_private_key", refuse)
    monkeypatch.setenv(sign_manifest.KEY_VARIABLE, PEM)
    capsys.readouterr()
    code = sign_manifest.main(["--root", str(tmp_path), "--repository", REPOSITORY])
    assert code == 1
    assert capsys.readouterr().out.strip() == "key_unreadable"
    assert not (tmp_path / "manifest.sig").exists()


def test_a_signing_run_prints_no_key_and_no_signature(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_public(tmp_path)
    first(tmp_path)
    monkeypatch.setenv(sign_manifest.KEY_VARIABLE, PEM)
    capsys.readouterr()
    code = sign_manifest.main(["--root", str(tmp_path), "--repository", REPOSITORY])
    assert code == 0
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert "PRIVATE" not in text and "BEGIN" not in text
    assert not re.search(
        r"[A-Za-z0-9+/]{43,}={0,2}", text
    )  # no base64 of 32 or 64 bytes


def test_the_private_folder_stays_format_1(tmp_path: Path) -> None:
    make_tree(tmp_path)
    assert not sharedlists.is_public(tmp_path)
    assert (tmp_path / "manifest.toml").read_text().startswith("format = 1\n")
    assert check_lists.main(["--root", str(tmp_path), "--today", "2026-12-02"]) == 0


def test_sign_writes_a_line_that_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_public(tmp_path)
    first(tmp_path)
    monkeypatch.setenv(sign_manifest.KEY_VARIABLE, PEM)
    args = ["--root", str(tmp_path), "--repository", REPOSITORY]
    capsys.readouterr()
    assert sign_manifest.main(args) == 0
    assert capsys.readouterr().out.strip() == f"signed sequence 1 key {KEY_ID}"
    line = (tmp_path / "manifest.sig").read_text()
    parts = line.split()
    assert parts[:4] == ["autark-lists-signature", "1", KEY_ID, "1"]
    KEY.public_key().verify(
        base64.b64decode(parts[4]), (tmp_path / "manifest.toml").read_bytes()
    )


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ("nokey", "key_missing"),
        ("badkey", "key_unreadable"),
        ("other", "key_not_listed"),
        ("repo", "wrong_repository"),
        ("file", "file_differs"),
    ],
)
def test_sign_refuses_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: str,
    code: str,
) -> None:
    make_public(tmp_path)
    first(tmp_path)
    repository = REPOSITORY
    pem = PEM
    if setup == "nokey":
        pem = ""
    elif setup == "badkey":
        pem = "not a key"
    elif setup == "other":
        pem = (
            Ed25519PrivateKey.from_private_bytes(bytes(range(9, 41)))
            .private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
            .decode("ascii")
        )
    elif setup == "repo":
        repository = "someone/else"
    else:
        (tmp_path / "fx" / "ecb_rates.csv").write_text("changed\n")
    monkeypatch.setenv(sign_manifest.KEY_VARIABLE, pem)
    capsys.readouterr()
    assert (
        sign_manifest.main(["--root", str(tmp_path), "--repository", repository]) == 1
    )
    out = capsys.readouterr().out
    assert out.strip() == code
    assert "PRIVATE" not in out
    assert not (tmp_path / "manifest.sig").exists()


def test_the_day_stamp_is_utc() -> None:
    now = datetime(2026, 12, 2, 3, 4, 5, tzinfo=UTC)
    text = sharedlists._with_sequence(
        'sequence = 0\nissued = ""\n', None, now, first=True
    )
    assert 'issued = "2026-12-02T03:04:05Z"' in text
