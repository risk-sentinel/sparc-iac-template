"""Tests for scripts/github_app_token.py (#780).

The signer is pure-stdlib RS256 because the UBI runner image ships no `openssl`.
Signatures are cross-verified against the `cryptography` library (a moto
dependency, already present in the test env) using keys generated at test time,
in both PKCS#1 and PKCS#8 form. No private key is committed. The GitHub API call
is stubbed; nothing here touches the network.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts/github_app_token.py"


@pytest.fixture(scope="module")
def mint():
    spec = importlib.util.spec_from_file_location("github_app_token", str(SCRIPT))
    module = importlib.util.module_from_spec(spec)
    sys.modules["github_app_token"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(k, fmt):
    return k.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=fmt,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


@pytest.mark.parametrize(
    "fmt",
    [serialization.PrivateFormat.TraditionalOpenSSL, serialization.PrivateFormat.PKCS8],
    ids=["pkcs1", "pkcs8"],
)
def test_jwt_signature_verifies_with_cryptography(mint, key, fmt):
    jwt = mint.make_app_jwt(123456, _pem(key, fmt), now=1_800_000_000)
    header_b64, payload_b64, sig_b64 = jwt.split(".")
    # Raises InvalidSignature on any mismatch.
    key.public_key().verify(
        _b64d(sig_b64),
        f"{header_b64}.{payload_b64}".encode(),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    assert json.loads(_b64d(header_b64)) == {"alg": "RS256", "typ": "JWT"}
    payload = json.loads(_b64d(payload_b64))
    # iss stays an INTEGER: the form this App has always been minted with.
    assert payload == {"iss": 123456, "iat": 1_800_000_000 - 60, "exp": 1_800_000_000 + 540}
    assert isinstance(payload["iss"], int)


def test_signature_is_rejected_for_a_different_key(mint, key):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwt = mint.make_app_jwt(1, _pem(key, serialization.PrivateFormat.TraditionalOpenSSL))
    h, p, s = jwt.split(".")
    with pytest.raises(Exception):
        other.public_key().verify(_b64d(s), f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())


def test_script_has_no_subprocess_or_third_party_imports():
    tree = ast.parse(SCRIPT.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "subprocess" not in imported, "the signer must not shell out (no openssl on the UBI runner)"
    assert imported <= {"__future__", "base64", "hashlib", "json", "os", "re", "sys", "time", "urllib"}


@pytest.mark.parametrize("raw,want", [("123", 123), ("  '123'\n", 123), ("﻿42", 42)])
def test_parse_id_tolerates_padding_and_quoting(mint, monkeypatch, raw, want):
    monkeypatch.setenv("X_ID", raw)
    assert mint.parse_id("X_ID") == want


def test_parse_id_without_digits_exits(mint, monkeypatch):
    monkeypatch.setenv("X_ID", "***")
    with pytest.raises(SystemExit):
        mint.parse_id("X_ID")


def test_main_masks_and_writes_token(mint, key, monkeypatch, tmp_path, capsys):
    out = tmp_path / "out"
    monkeypatch.setenv("DIAGRAM_BOT_APP_ID", "123")
    monkeypatch.setenv("DIAGRAM_BOT_INSTALLATION_ID", "456")
    monkeypatch.setenv("DIAGRAM_BOT_PRIVATE_KEY", _pem(key, serialization.PrivateFormat.TraditionalOpenSSL))
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    seen = {}

    def fake_urlopen(req):
        seen["url"] = req.full_url
        seen["auth"] = req.get_header("Authorization")
        return io.BytesIO(json.dumps({"token": "ghs_test"}).encode())

    monkeypatch.setattr(mint.urllib.request, "urlopen", fake_urlopen)
    mint.main()
    assert seen["url"] == "https://api.github.com/app/installations/456/access_tokens"
    assert seen["auth"].startswith("Bearer ") and seen["auth"].count(".") == 2
    assert "::add-mask::ghs_test" in capsys.readouterr().out
    assert out.read_text() == "token=ghs_test\n"


def test_main_rejects_a_missing_key(mint, monkeypatch, tmp_path):
    monkeypatch.setenv("DIAGRAM_BOT_APP_ID", "1")
    monkeypatch.setenv("DIAGRAM_BOT_INSTALLATION_ID", "2")
    monkeypatch.setenv("DIAGRAM_BOT_PRIVATE_KEY", "")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    with pytest.raises(SystemExit):
        mint.main()
