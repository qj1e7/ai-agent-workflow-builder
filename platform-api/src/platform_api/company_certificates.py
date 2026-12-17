"""The company's own certificates (ADR 0071, section 9). COMPANY_CERTIFICATES names one file, or
holds its text, with the certificates of the company's own authority. platform-api trusts them on
top of the public ones, for every call it makes, and never instead of them. deploy/n8n/
company-certificates.cjs does the same for n8n, with the same checks.

Checking is never turned off. A file that can't be used stops the start, as a system would
otherwise look down when it is the file that is wrong. An expired certificate doesn't, since that
would take the platform down on an ordinary restart. It vouches for nothing, so calls that need it
fail, and the log and Settings, Systems name it. It stays in the bundle, so that OpenSSL says it has
ended, not that it is unknown."""

import logging
import tempfile
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

import certifi
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from platform_api.auth import ConfigError

log = logging.getLogger(__name__)

SETTING = "COMPANY_CERTIFICATES"
TRUSTED = "SSL_CERT_FILE"
"""What httpx and Python's own TLS read their trusted certificates from."""


WARN_BEFORE: Final = timedelta(days=14)
"""As a key that runs out is warned of (orchestration/connections.py)."""
ENDS_SOON: Final = (
    "The company certificate {name} ends on {day}. Ask the team that runs the platform to add the "
    "new one to COMPANY_CERTIFICATES before then."
)
ENDED: Final = (
    "The company certificate {name} ended on {day}. Systems that still need it can’t be reached. "
    "Ask the team that runs the platform to replace it in COMPANY_CERTIFICATES."
)


@dataclass(frozen=True)
class CompanyCertificate:
    name: str
    ends: datetime


def company_certificates_from_env(env: Mapping[str, str]) -> tuple[CompanyCertificate, ...]:
    given = env.get(SETTING, "").strip()
    return tuple(_described(one) for one in _read_all(given)) if given else ()


def end_warnings(company: tuple[CompanyCertificate, ...], now: datetime) -> tuple[str, ...]:
    return tuple(
        (ENDED if one.ends <= now else ENDS_SOON).format(name=one.name, day=_day(one.ends))
        for one in company
        if one.ends - now <= WARN_BEFORE
    )


def trust_company_certificates(env: MutableMapping[str, str]) -> None:
    """Call it before anything opens a connection, as a client reads `TRUSTED` when it is made."""
    given = env.get(SETTING, "").strip()
    if not given:
        return
    company = _read_all(given)
    for one in map(_described, company):
        if one.ends <= datetime.now(UTC):
            log.warning("%s", ENDED.format(name=one.name, day=_day(one.ends)))
    public = Path(env.get(TRUSTED) or certifi.where()).read_bytes()
    both = [public.rstrip() + b"\n", *(one.public_bytes(Encoding.PEM) for one in company)]
    trusted = Path(tempfile.mkdtemp(prefix="trusted-")) / "certificates.pem"
    trusted.write_bytes(b"".join(both))
    env[TRUSTED] = str(trusted)


def _read_all(given: str) -> list[x509.Certificate]:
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
    return found


def _described(one: x509.Certificate) -> CompanyCertificate:
    return CompanyCertificate(one.subject.rfc4514_string(), one.not_valid_after_utc)


def _day(when: datetime) -> str:
    return f"{when.day} {when:%b %Y}"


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
