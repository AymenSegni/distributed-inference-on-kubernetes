"""Generate disposable inputs for the Part 9 CPU-lab security cases.

Writes into OUT (git-ignored lab state; never commit it):
  ca.crt, ca.key, tls.crt, tls.key    a lab CA and a gateway certificate for assistant.example.com
  jwks.json                           the lab identity provider's public key set
  salts/<tenant>                      one 256-bit hex salt per tenant
  api-key                             the support-ops API key
  model-signing.key                   an EC P-256 key for signing the lab model
  lab-inputs.env                      the DI_SEC_* variables the cases read

Every value is generated here, at random, for one disposable lab. Tokens are
signed by a key that exists only in OUT and expire after six hours.

Usage: uv run --no-project --python 3.12 --with cryptography==51.0.1 \
         python tests/security/lab/make_inputs.py OUT
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import secrets
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import NameOID

HOST = "assistant.example.com"
ISSUER = "https://idp.example.com"
AUDIENCE = "support-assistant"
KID = "di-lab-1"
TENANTS = ("helpdesk", "contract-review", "support-ops")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def pem_key(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def certificate(subject: str, issuer_name: x509.Name, issuer_key, public_key, *, ca: bool, now: dt.datetime) -> x509.Certificate:
    builder = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
        .issuer_name(issuer_name)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()), critical=False)
    )
    if ca:
        builder = builder.add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
    else:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(subject)]), critical=False)
        builder = builder.add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


def jwt(key: rsa.RSAPrivateKey, claims: dict) -> str:
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT", "kid": KID}, separators=(",", ":")).encode())
    payload = b64url(json.dumps(claims, separators=(",", ":")).encode())
    signature = key.sign(f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{b64url(signature)}"


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "salts").mkdir(exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)

    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_cert = certificate("di-operate lab CA", x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "di-operate lab CA")]), ca_key, ca_key.public_key(), ca=True, now=now)
    tls_key = ec.generate_private_key(ec.SECP256R1())
    tls_cert = certificate(HOST, ca_cert.subject, ca_key, tls_key.public_key(), ca=False, now=now)
    (out / "ca.key").write_bytes(pem_key(ca_key))
    (out / "ca.crt").write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    (out / "tls.key").write_bytes(pem_key(tls_key))
    (out / "tls.crt").write_bytes(tls_cert.public_bytes(serialization.Encoding.PEM))

    idp_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = idp_key.public_key().public_numbers()
    jwks = {"keys": [{"kty": "RSA", "kid": KID, "use": "sig", "alg": "RS256",
                      "n": b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
                      "e": b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big"))}]}
    (out / "jwks.json").write_text(json.dumps(jwks))

    iat = int(now.timestamp())

    def token(tenant: str, objective: str, *, expired: bool = False, audience: str = AUDIENCE) -> str:
        exp = iat - 3600 if expired else iat + 6 * 3600
        return jwt(idp_key, {"iss": ISSUER, "aud": audience, "sub": f"lab-{tenant}", "tenant": tenant,
                             "objective": objective, "iat": exp - 7200 if expired else iat, "exp": exp})

    salts = {t: secrets.token_hex(32) for t in TENANTS}
    for tenant, salt in salts.items():
        (out / "salts" / tenant).write_text(salt)
    api_key = secrets.token_hex(24)
    (out / "api-key").write_text(api_key)
    (out / "model-signing.key").write_bytes(pem_key(ec.generate_private_key(ec.SECP256R1())))

    env = {
        "DI_SEC_LAB": "1",
        "DI_SEC_HOST": HOST,
        "DI_SEC_ADDRESS": "127.0.0.1",
        "DI_SEC_APPS_PORT": "18443",
        "DI_SEC_BATCH_PORT": "18444",
        "DI_SEC_CA_FILE": str((out / "ca.crt").resolve()),
        "DI_SEC_TOKEN_HELPDESK": token("helpdesk", "support-chat"),
        "DI_SEC_TOKEN_CONTRACT_REVIEW": token("contract-review", "support-documents"),
        "DI_SEC_API_KEY_SUPPORT_OPS": api_key,
        "DI_SEC_TOKEN_EXPIRED": token("helpdesk", "support-chat", expired=True),
        "DI_SEC_TOKEN_UNKNOWN_TENANT": token("unknown-tenant", "support-chat"),
        "DI_SEC_TOKEN_MISMATCHED": token("helpdesk", "support-documents"),
        "DI_SEC_TOKEN_WRONG_AUDIENCE": token("helpdesk", "support-chat", audience="another-service"),
        "DI_SEC_RECORDER_URL": "http://127.0.0.1:18081",
        "DI_SEC_QUOTA_HELPDESK_PER_MINUTE": "5",
        "DI_SEC_KUBECTL_CONTEXT": "kind-di-operate-cpu",
        "DI_SEC_TAMPERED_POD": "support-artifacts/verify-tampered",
    }
    for tenant, salt in salts.items():
        env[f"DI_SEC_SALT_SHA256_{tenant.upper().replace('-', '_')}"] = hashlib.sha256(salt.encode()).hexdigest()
    (out / "lab-inputs.env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    for path in out.rglob("*"):
        if path.is_file():
            path.chmod(0o600)
    print(f"wrote lab inputs to {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
