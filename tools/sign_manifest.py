"""Signs manifest.toml with Ed25519 (spec 0162, AC-19). Runs only in the public repository.

python tools/sign_manifest.py [--root PATH] [--repository OWNER/NAME]

The private key comes only from the environment variable LIST_SIGNING_KEY (an unencrypted
PKCS#8 PEM). The tool checks every file of the manifest against its size and SHA-256, that the
manifest is format 2 and names this repository (--repository, else GITHUB_REPOSITORY), and that
the id of the key is in list_keys.toml of the folder. It signs, verifies its own signature,
writes manifest.sig and prints only ``signed sequence <n> key <id>``. On any fault it writes
nothing, prints one code and exits 1. It never prints, logs or writes key material.
"""

import argparse
import base64
import binascii
import hashlib
import os
import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_pem_private_key,
)

KEY_VARIABLE = "LIST_SIGNING_KEY"
TOP_KEYS = {"format", "repository", "sequence", "issued", "list"}


class Fault(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _trusted_ids(root: Path) -> set[str]:
    try:
        document = tomllib.loads((root / "list_keys.toml").read_text("utf-8"))
    except OSError, UnicodeDecodeError, tomllib.TOMLDecodeError:
        return set()
    found: set[str] = set()
    for entry in document.get("key", []):
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            found.add(entry["id"])
    return found


def _private_key() -> Ed25519PrivateKey:
    pem = os.environ.get(KEY_VARIABLE, "")
    if not pem.strip():
        raise Fault("key_missing")
    try:
        key = load_pem_private_key(pem.encode("utf-8"), password=None)
    except ValueError, TypeError, UnicodeEncodeError, UnsupportedAlgorithm:
        raise Fault("key_unreadable") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise Fault("key_unreadable")
    return key


def _read_manifest(root: Path, repository: str | None) -> tuple[bytes, int]:
    try:
        raw = (root / "manifest.toml").read_bytes()
        document = tomllib.loads(raw.decode("utf-8"))
    except OSError, UnicodeDecodeError, tomllib.TOMLDecodeError:
        raise Fault("manifest_unreadable") from None
    sequence = document.get("sequence")
    if (
        set(document) != TOP_KEYS
        or document.get("format") != 2
        or type(sequence) is not int
        or not 1 <= sequence <= 2**53
        or not isinstance(document.get("list"), list)
    ):
        raise Fault("manifest_unreadable")
    named = document.get("repository")
    if (
        repository is None
        or not isinstance(named, str)
        or (named.casefold() != repository.casefold())
    ):
        raise Fault("wrong_repository")
    for entry in document["list"]:
        for item in entry.get("file", []) if isinstance(entry, dict) else []:
            try:
                data = (root / item["path"]).read_bytes()
            except OSError, KeyError, TypeError:
                raise Fault("file_differs") from None
            if (
                item.get("bytes") != len(data)
                or item.get("sha256") != hashlib.sha256(data).hexdigest()
            ):
                raise Fault("file_differs")
    return raw, sequence


def sign(root: Path, repository: str | None) -> tuple[str, int, str]:
    """The signature line, the sequence and the key id. Raises ``Fault``; writes nothing."""
    key = _private_key()
    raw, sequence = _read_manifest(root, repository)
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    key_id = hashlib.sha256(public).hexdigest()[:16]
    if key_id not in _trusted_ids(root):
        raise Fault("key_not_listed")
    signature = key.sign(raw)
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, raw)
    except InvalidSignature:
        raise Fault("key_unreadable") from None
    line = (
        f"autark-lists-signature 1 {key_id} {sequence} "
        f"{base64.b64encode(signature).decode('ascii')}\n"
    )
    if not re.fullmatch(
        r"autark-lists-signature 1 [0-9a-f]{16} \d+ [A-Za-z0-9+/]{86}==\n", line
    ):
        raise Fault("key_unreadable")
    return line, sequence, key_id


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parent.parent
    )
    parser.add_argument("--repository", default=None)
    args = parser.parse_args(argv)
    repository = args.repository or os.environ.get("GITHUB_REPOSITORY") or None
    try:
        line, sequence, key_id = sign(args.root, repository)
    except Fault as fault:
        print(fault.code)
        return 1
    except binascii.Error:
        print("key_unreadable")
        return 1
    (args.root / "manifest.sig").write_text(line, encoding="ascii", newline="\n")
    print(f"signed sequence {sequence} key {key_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
