"""The company's own certificates (ADR 0071, section 9). COMPANY_CERTIFICATES names one file, or
holds its text, with the certificates of the company's own authority. platform-api trusts them on
top of the public ones, for every call it makes, and never instead of them. deploy/n8n/
company-certificates.cjs does the same for n8n, with the same checks.

Checking is never turned off. A file that can't be used stops the start, as a system would
otherwise look down when it is the file that is wrong."""

import tempfile
from collections.abc import MutableMapping
from datetime import UTC, datetime
from pathlib import Path

import certifi
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from platform_api.auth import ConfigError

SETTING = "COMPANY_CERTIFICATES"
TRUSTED = "SSL_CERT_FILE"
"""What httpx and Python's own TLS read their trusted certificates from."""


def trust_company_certificates(env: MutableMapping[str, str]) -> None:
    """Call it before anything opens a connection, as a client reads `TRUSTED` when it is made."""
    given = env.get(SETTING, "").strip()
    if not given:
        return
    company = company_certificates(given, datetime.now(UTC))
    public = Path(env.get(TRUSTED) or certifi.where()).read_bytes()
    both = [public.rstrip() + b"\n", *(one.public_bytes(Encoding.PEM) for one in company)]
    trusted = Path(tempfile.mkdtemp(prefix="trusted-")) / "certificates.pem"
    trusted.write_bytes(b"".join(both))
    env[TRUSTED] = str(trusted)


def company_certificates(given: str, now: datetime) -> list[x509.Certificate]:
    text = given.encode() if "-----BEGIN" in given else _read(given)
    if b"PRIVATE KEY-----" in text:
        raise ConfigError(f"{SETTING} holds a private key. Give the certificates alone.")
    try:
        found = x509.load_pem_x509_certificates(text)
    except ValueError:
        found = []
    if not found or len(found) != text.count(b"-----BEGIN"):
        raise ConfigError(
            f"{SETTING} holds no certificate, or one that can’t be read. Give a PEM file, whose "
            "certificates each start with -----BEGIN CERTIFICATE-----."
        )
    for one in found:
        name = one.subject.rfc4514_string()
        if not _is_authority(one):
            raise ConfigError(
                f"{SETTING} holds {name}, which is one server’s certificate. Give the "
                "certificate of the authority that signed it."
            )
        if one.not_valid_after_utc <= now:
            raise ConfigError(
                f"{SETTING} holds {name}, which expired on {one.not_valid_after_utc:%d %b %Y}. "
                "Put the new one in its place."
            )
        if one.not_valid_before_utc > now:
            raise ConfigError(
                f"{SETTING} holds {name}, which starts on {one.not_valid_before_utc:%d %b %Y}."
            )
    return found


def _read(path: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError:
        raise ConfigError(f"{SETTING} names {path}, which can’t be read.") from None


def _is_authority(certificate: x509.Certificate) -> bool:
    try:
        return certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound, ValueError:
        return False
