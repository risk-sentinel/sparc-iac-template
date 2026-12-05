#!/usr/bin/env python3
"""Mint a GitHub App installation token with the Python standard library only.

Used by the workflows that push as the diagram-bot App (deploy-on-merge,
publish-public-template, template-evidence-refresh). The JWT is signed RS256
in pure Python, so nothing depends on the runner image shipping a signing tool:
the UBI runner (v0.7.0+) has no `openssl`, which broke the earlier
`openssl dgst -sign` implementation (#780). The private key never touches disk.

Inputs (environment):
  DIAGRAM_BOT_APP_ID           App id (digits are extracted; see parse_id)
  DIAGRAM_BOT_INSTALLATION_ID  Installation id (same)
  DIAGRAM_BOT_PRIVATE_KEY      RSA private key PEM, PKCS#1 or PKCS#8
  GITHUB_OUTPUT                Step-output file; `token=<token>` is appended

The token is masked (`::add-mask::`) before it is written anywhere.

`iss` is sent as an INTEGER. That is what this App has always been minted
with; the workflows record GitHub rejecting the string form with "'Issuer'
claim ('iss') must be an Integer", and it is why actions/create-github-app-token
(which sends a string) is not used here.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.request

# ASN.1 DigestInfo prefix for SHA-256 (RFC 8017 §9.2), prepended to the digest
# to build the PKCS#1 v1.5 signature payload.
_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _der_read_tlv(data: bytes, i: int):
    """Read one ASN.1 DER tag-length-value at offset i; return (tag, value, next_i)."""
    tag = data[i]
    length = data[i + 1]
    i += 2
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(data[i : i + n], "big")
        i += n
    return tag, data[i : i + length], i + length


def rsa_n_d_from_pem(pem: str) -> tuple[int, int]:
    """Extract (modulus n, private exponent d) from an RSA private key PEM.

    Handles both PKCS#1 (`BEGIN RSA PRIVATE KEY`, what GitHub issues for Apps)
    and PKCS#8 (`BEGIN PRIVATE KEY`, PrivateKeyInfo wrapping the PKCS#1 DER).
    """
    der = base64.b64decode("".join(l for l in pem.strip().splitlines() if "-----" not in l))
    _, seq, _ = _der_read_tlv(der, 0)  # outer SEQUENCE body
    _, _version, i = _der_read_tlv(seq, 0)
    tag1, val1, i = _der_read_tlv(seq, i)
    if tag1 == 0x30:  # PKCS#8: AlgorithmIdentifier SEQUENCE, then OCTET STRING = PKCS#1
        _, pkcs1, _ = _der_read_tlv(seq, i)
        _, inner, _ = _der_read_tlv(pkcs1, 0)
        _, _v2, j = _der_read_tlv(inner, 0)  # version
        _, n_b, j = _der_read_tlv(inner, j)  # modulus
        _, _e, j = _der_read_tlv(inner, j)  # publicExponent
        _, d_b, _ = _der_read_tlv(inner, j)  # privateExponent
        return int.from_bytes(n_b, "big"), int.from_bytes(d_b, "big")
    # PKCS#1: val1 is the modulus, then publicExponent, then privateExponent.
    n = int.from_bytes(val1, "big")
    _, _e, i = _der_read_tlv(seq, i)
    _, d_b, _ = _der_read_tlv(seq, i)
    return n, int.from_bytes(d_b, "big")


def rs256_sign(signing_input: bytes, n: int, d: int) -> bytes:
    """RSASSA-PKCS1-v1_5 with SHA-256."""
    k = (n.bit_length() + 7) // 8
    t = _SHA256_DIGESTINFO + hashlib.sha256(signing_input).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(k, "big")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_app_jwt(app_id: int, private_key_pem: str, now: int | None = None) -> str:
    now = int(time.time()) if now is None else now
    header = json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode()
    payload = json.dumps(
        {"iss": app_id, "iat": now - 60, "exp": now + 540},
        separators=(",", ":"),
    ).encode()
    signing_input = f"{b64url(header)}.{b64url(payload)}".encode()
    n, d = rsa_n_d_from_pem(private_key_pem)
    return f"{signing_input.decode()}.{b64url(rs256_sign(signing_input, n, d))}"


def parse_id(env_name: str) -> int:
    """Extract the digits from an id secret.

    Earlier mints failed because the secret was whitespace- or quote-wrapped,
    producing "invalid literal for int() with base 10: '***'" (the value masked
    in the error). Taking just the digits tolerates BOMs, quoting and padding.
    """
    raw = os.environ.get(env_name, "")
    match = re.search(r"\d+", raw)
    if not match:
        print(f"::error::{env_name} contains no digits (length={len(raw)})")
        sys.exit(1)
    return int(match.group())


def main() -> None:
    app_id = parse_id("DIAGRAM_BOT_APP_ID")
    installation_id = parse_id("DIAGRAM_BOT_INSTALLATION_ID")
    private_key = os.environ.get("DIAGRAM_BOT_PRIVATE_KEY", "")
    if "PRIVATE KEY" not in private_key:
        print("::error::DIAGRAM_BOT_PRIVATE_KEY is empty or not a PEM private key")
        sys.exit(1)

    jwt = make_app_jwt(app_id, private_key)
    req = urllib.request.Request(
        f"https://api.github.com/app/installations/{installation_id}/access_tokens",
        method="POST",
        headers={
            "Authorization": f"Bearer {jwt}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req) as r:
        token = json.loads(r.read())["token"]

    # Mask the token in subsequent log output, then export it as a step output.
    print(f"::add-mask::{token}")
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        f.write(f"token={token}\n")


if __name__ == "__main__":
    main()
