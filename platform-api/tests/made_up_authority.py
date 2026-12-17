"""Certificates made when a test runs, so none is in the repository. scripts/company-certificates/
check.py makes its own the same way, for a real n8n."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from cryptography.x509.oid import NameOID

DAY = timedelta(days=1)


def private_text(key: ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


class Authority:
    def __init__(
        self, name: str = "Made-up company", starts: timedelta = -DAY, ends: timedelta = DAY
    ) -> None:
        self._name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        self.key = ec.generate_private_key(ec.SECP384R1())
        self._made = self._signed(self._name, self.key, starts, ends, None)
        self.pem = self._made.public_bytes(Encoding.PEM).decode()

    def again(self, starts: timedelta, ends: timedelta) -> str:
        """The authority's certificate for other days, as when a company renews it."""
        made = self._signed(self._name, self.key, starts, ends, None)
        return made.public_bytes(Encoding.PEM).decode()

    def _signed(
        self,
        subject: x509.Name,
        key: ec.EllipticCurvePrivateKey,
        starts: timedelta,
        ends: timedelta,
        host: str | None,
    ) -> x509.Certificate:
        now = datetime.now(UTC)
        made = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self._name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now + starts)
            .not_valid_after(now + ends)
            .add_extension(x509.BasicConstraints(ca=host is None, path_length=None), critical=True)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self.key.public_key()), False
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
        )
        if host is None:
            made = made.add_extension(
                x509.KeyUsage(
                    digital_signature=False,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
        else:
            made = made.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), False)
        return made.sign(self.key, hashes.SHA256())

    def for_host(self, host: str, starts: timedelta = -DAY, ends: timedelta = DAY) -> str:
        """A server's certificate with its key, as one PEM text."""
        key = ec.generate_private_key(ec.SECP384R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
        made = self._signed(name, key, starts, ends, host)
        return made.public_bytes(Encoding.PEM).decode() + private_text(key)

    def write(self, folder: Path) -> Path:
        path = folder / "company.pem"
        path.write_text(self.pem)
        return path
