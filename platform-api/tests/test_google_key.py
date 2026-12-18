"""What a person may paste for a Google service account (ADR 0078, section 2, point 1)."""

import base64
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    NoEncryption,
    PrivateFormat,
)

from platform_api.orchestration.google_key import (
    NOT_A_KEY,
    NOT_A_SERVICE_ACCOUNT,
    THE_WHOLE_FILE,
    NotThis,
    account_email,
    private_key,
)
from tests.google_account import EMAIL, body_of, key_file, made_up_key

KEY = made_up_key()


def pem(key: Any, form: PrivateFormat, locked: bool = False) -> str:
    lock = BestAvailableEncryption(b"a-made-up-word") if locked else NoEncryption()
    return key.private_bytes(Encoding.PEM, form, lock).decode()


@pytest.mark.parametrize(
    "pasted",
    [
        KEY,
        KEY.replace("\n", "\r\n"),
        KEY.replace("\n", "\\n"),
        f'"{KEY}",'.replace("\n", "\\n"),
        KEY.replace("\n", " "),
        KEY.replace("\n", ""),
        f"\n  {KEY}  \n",
    ],
    ids=[
        "the-file-s-lines",
        "windows-lines",
        "backslash-n",
        "with-the-file-s-quotes",
        "spaces-as-a-password-box-pastes",
        "no-breaks-at-all",
        "space-around-it",
    ],
)
def test_the_key_is_the_same_however_it_was_pasted(pasted: str):
    assert private_key(pasted) == KEY


def test_the_older_form_of_the_same_kind_of_key_is_taken_too():
    made = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    old = pem(made, PrivateFormat.TraditionalOpenSSL)
    assert private_key(old) == pem(made, PrivateFormat.PKCS8)


@pytest.mark.parametrize(
    "pasted",
    [
        key_file(KEY),
        key_file(KEY).replace("\n", " "),
        key_file(KEY).removeprefix("{"),
        '"private_key": "' + KEY.replace("\n", "\\n") + '",',
    ],
    ids=["the-file", "the-file-on-one-line", "the-file-but-its-first-mark", "its-line-in-the-file"],
)
def test_the_whole_key_file_is_refused_with_what_to_paste(pasted: str):
    assert private_key(pasted) == NotThis(THE_WHOLE_FILE)
    assert "Paste only the value of private_key" in THE_WHOLE_FILE


@pytest.mark.parametrize(
    "pasted",
    [
        "not-a-key",
        EMAIL,
        KEY[:-40],
        KEY.replace("-----END", "END"),
        "\n".join(KEY.splitlines()[1:-1]),
        KEY.replace(body_of(KEY)[3], ""),
        KEY.replace(body_of(KEY)[3], "?" * 64),
        KEY + KEY,
        pem(ec.generate_private_key(ec.SECP384R1()), PrivateFormat.PKCS8),
        pem(rsa.generate_private_key(65537, 3072), PrivateFormat.PKCS8, locked=True),
        KEY.replace("\n", "\n" + " " * 20_000),
    ],
    ids=[
        "words",
        "the-email",
        "cut-short",
        "a-broken-end",
        "without-its-ends",
        "a-line-missing",
        "a-line-that-isn-t-a-key-s",
        "two-keys",
        "another-kind-of-key",
        "a-locked-key",
        "far-too-long",
    ],
)
def test_what_isn_t_a_whole_key_is_refused_and_never_repeated(pasted: str):
    assert private_key(pasted) == NotThis(NOT_A_KEY)


def test_an_email_is_read_as_google_writes_it():
    assert account_email(f"  {EMAIL.upper()} ") == EMAIL
    assert account_email(f'"{EMAIL}",') == EMAIL
    assert account_email("1234-compute@developer.gserviceaccount.com") == (
        "1234-compute@developer.gserviceaccount.com"
    )
    assert account_email("wf@made-up.example.com.iam.gserviceaccount.com") != NotThis(
        NOT_A_SERVICE_ACCOUNT
    )


@pytest.mark.parametrize(
    "pasted",
    [
        "someone@example.test",
        "gserviceaccount.com",
        f"{EMAIL}.example.test",
        f"{EMAIL} and more",
        KEY,
        key_file(KEY),
        base64.b64encode(KEY.encode()).decode(),
    ],
)
def test_nothing_but_a_service_account_s_email_is_kept_as_the_account(pasted: str):
    """Everyone signed in sees the account, so a key in the wrong box must not become one."""
    assert account_email(pasted) == NotThis(NOT_A_SERVICE_ACCOUNT)
