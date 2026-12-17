"""A made-up Google service account. Its key is built as the tests run, so none is in the repo."""

import json
from functools import cache

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

EMAIL = "workflows@made-up-project.iam.gserviceaccount.com"


@cache
def made_up_key(number: int = 0) -> str:
    """As Google's file holds it, once read. Another number gives another key."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()


def key_file(key: str) -> str:
    return json.dumps(
        {
            "type": "service_account",
            "project_id": "made-up-project",
            "private_key_id": "made-up",
            "private_key": key,
            "client_email": EMAIL,
        },
        indent=2,
    )


def body_of(key: str) -> list[str]:
    """The key's own lines, which no log, answer or error may hold."""
    return [line for line in key.splitlines() if line and not line.startswith("-----")]
