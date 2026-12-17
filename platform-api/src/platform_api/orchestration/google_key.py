"""A Google service account's email and private key as a person pastes them, read as n8n can use
them (ADR 0078, section 2). Pure, and no words here repeat what was pasted."""

import re
from dataclasses import dataclass
from typing import Final

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    load_pem_private_key,
)

NOT_A_SERVICE_ACCOUNT: Final = (
    "That isn’t a service account’s email. Paste client_email from Google’s key file. It ends in "
    "gserviceaccount.com."
)
THE_WHOLE_FILE: Final = (
    "That’s more of Google’s key file than its key. Paste only the value of private_key, from "
    "BEGIN PRIVATE KEY to END PRIVATE KEY, with the dashes at both ends."
)
NOT_A_KEY: Final = (
    "That isn’t a whole private key. Copy the value of private_key from Google’s key file again, "
    "from BEGIN PRIVATE KEY to END PRIVATE KEY, with the dashes at both ends."
)
_EMAIL: Final = re.compile(r"[a-z0-9.-]+@(?:[a-z0-9-]+\.)+gserviceaccount\.com")
_KEY: Final = re.compile(
    r"-----BEGIN (?P<kind>(?:RSA )?PRIVATE KEY)-----(?P<body>.+)-----END (?P=kind)-----", re.DOTALL
)
_LONGEST: Final = 16_384


@dataclass(frozen=True)
class NotThis:
    """What a person pasted isn't what the field takes."""

    words: str


def account_email(given: str) -> str | NotThis:
    """Everyone signed in sees the email, and deploy records keep it unsealed, so nothing but an
    email gets through: not the key file pasted in the wrong box."""
    email = given.strip().strip('",').lower()
    return email if _EMAIL.fullmatch(email) else NotThis(NOT_A_SERVICE_ACCOUNT)


def private_key(given: str) -> str | NotThis:
    """The key with the line breaks Google gave it. A password box turns them into spaces or takes
    them out, and Google's file writes each as a backslash and an n."""
    text = given.strip()
    if text.startswith("{") or '"private_key' in text or '"client_email"' in text:
        return NotThis(THE_WHOLE_FILE)
    plain = text.strip("\"',").replace("\\r", "").replace("\\n", "\n").strip()
    found = _KEY.fullmatch(plain) if len(plain) <= _LONGEST else None
    if found is None:
        return NotThis(NOT_A_KEY)
    kind, body = found["kind"], "".join(found["body"].split())
    lines = [body[at : at + 64] for at in range(0, len(body), 64)]
    pem = "\n".join((f"-----BEGIN {kind}-----", *lines, f"-----END {kind}-----"))
    try:
        key = load_pem_private_key(pem.encode(), None)
    except Exception:  # cryptography raises several kinds, and each may quote the key.
        return NotThis(NOT_A_KEY)
    if not isinstance(key, RSAPrivateKey):
        return NotThis(NOT_A_KEY)
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
