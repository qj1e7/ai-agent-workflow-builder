"""Secrets are masked before a trace leaves the process (ADR 0050)."""

import json
import re
import threading
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final, NamedTuple, cast

from pydantic import BaseModel

MASKED: Final = "[masked]"
# Settings whose names end like this hold secrets. A shorter value is too common a string to mask.
SECRET_NAME: Final = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CONNECTION_STRING)$")
SHORTEST_SECRET: Final = 8


class _Required(NamedTuple):
    """The middle expression must match somewhere for the full expression to match."""

    before: str
    part: str
    after: str
    ignore_case: bool = False

    def source(self) -> str:
        # The fast search uses lowercase ASCII for these alternatives.
        if self.ignore_case and re.fullmatch(r"[a-z]+(?:\|[a-z]+)*", self.part) is None:
            raise ValueError("A folded search needs lowercase ASCII words")
        middle = f"(?i:{self.part})" if self.ignore_case else self.part
        return self.before + middle + self.after


_SHAPES: Final[tuple[str | _Required, ...]] = (
    r"sk-ant-[A-Za-z0-9_\-]{8,}",
    # The long vendor forms are never a word, so they are found even glued to a letter.
    r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}",
    r"sk-lf-[0-9a-f\-]{36}",
    r"sk-or-v1-[0-9a-f]{64}",
    # Not glued to a letter, so "task-management-workflow" is a word. An escape that ends in a
    # letter, as \n or a unicode escape in JSON text, %3D in a URL or =3D in an email, is not a
    # word. The first check, for sk- itself, keeps the others from running at every letter.
    _Required(
        r"(?=sk-)(?:(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4})|(?<=[%=][0-9A-Fa-f]{2})|(?<![A-Za-z]))",
        "sk-",
        r"[A-Za-z0-9_\-]{16,}",
    ),
    r"[sr]k_(?:live|test)_[A-Za-z0-9]{20,}",
    r"gh[pousr]_[A-Za-z0-9]{16,}",
    r"github_pat_[A-Za-z0-9_]{16,}",
    r"gl(?:pat|rt|dt|ptt|soat)-[A-Za-z0-9_\-]{16,}",
    r"(?:AKIA|ASIA)[0-9A-Z]{16}",
    r"xox[abcdeprs]-[A-Za-z0-9%\-]{10,}",
    r"xapp-[0-9]-[A-Za-z0-9\-]{10,}",
    r"npm_[A-Za-z0-9]{36}",
    r"pypi-AgEIcHlwaS5vcmc[A-Za-z0-9_\-]{50,}",
    r"hf_[A-Za-z0-9]{34}",
    r"sq[upa]_[0-9a-f]{40}",
    # An Entra (Azure AD) app's client secret: 40 letters, with Q~ after the fourth.
    _Required(r"[A-Za-z0-9_~.]{3}\d", "Q~", r"[A-Za-z0-9_~.\-]{31,34}"),
    r"hooks\.slack\.com/(?:services|triggers|workflows)/[A-Za-z0-9_/\-]+",
    r"webhook\.office\.com/[A-Za-z0-9@_/\-]+",
    r"ATATT[A-Za-z0-9_=\-]{16,}",
    r"AIza[A-Za-z0-9_\-]{35}",
    _Required("", "accountkey|sharedaccesskey", r"=[A-Za-z0-9+/=]{32,}", ignore_case=True),
    r"sig=[A-Za-z0-9%+/=_\-]{40,}",
    # 40 hex letters are also a git commit's SHA, so they are a key only just after a word that
    # names one, as "token: <hex>" or "my PAT <hex>", and never in "commit <hex> fixed it".
    _Required(r"(?i:token|key|secret|password|pat|auth)\b\W{1,10}", r"[0-9a-f]{40}\b", ""),
    # A password in a URL, as postgresql://app:password@db or redis://:password@host with no
    # user, with its slashes escaped or not.
    r":\\?/\\?/[^\s:/@]*:[^\s/@]+@",
    # A signed token's letters are also the letters around it, as in token_eyJ..., so it is read
    # from where that run of letters starts: after any other mark, or after a backslash. After an
    # escape such as \n or a unicode escape it starts past the escape, so JSON text stays JSON.
    # Read from each eyJ instead, "eyJ-eyJ-..." would be read again at each one, in quadratic time.
    _Required(
        r"(?:(?<=\\)(?![bfnrt]|u[0-9A-Fa-f]{4})|(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4})"
        r"|(?<![A-Za-z0-9_\-\\]))"
        r"(?=[A-Za-z0-9_\-]*?eyJ)[A-Za-z0-9_\-]++",
        r"\.eyJ",
        r"[A-Za-z0-9_\-]++\.[A-Za-z0-9_\-]+",
    ),
    # A private key is read to its END line, or to a quote. From a quote it goes on through each
    # base64 line after a quote, comma, plus or newline, as in a JSON array of lines or
    # "..." + "...". So masked JSON stays JSON, and a JSON field's name is never taken. Its BEGIN
    # line alone is a match, which is all a refusal needs. Possessive, so nothing is read twice.
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----(?:[^"\\-]|\\(?!")|-(?!----END))*+'
    r"(?:-----END [A-Z ]*PRIVATE KEY-----"
    r'|(?:(?:\\[nr]|[\s",+])++[A-Za-z0-9+/=]{16,}+(?!\\?"\s*:))*+)',
    # A credential after Bearer holds a digit, +, / or =, or is a long run of letters, so
    # "bearer instruments" stays.
    _Required(
        "",
        "bearer",
        r"\s+(?=[A-Za-z._~\-]*[0-9+/=]|[A-Za-z]{24})[A-Za-z0-9._~+/=\-]{8,}",
        ignore_case=True,
    ),
    # Basic carries base64 with a digit, +, / or =, so "a basic 2-step-approval-flow" stays.
    _Required("", "basic", r"\s+(?=[A-Za-z]*[0-9+/=])[A-Za-z0-9+/=]{8,}", ignore_case=True),
)
KEY_SHAPE_SOURCES: Final = tuple(
    shape if isinstance(shape, str) else shape.source() for shape in _SHAPES
)
"""Each shape of a key the masker knows: OpenAI, OpenRouter, Anthropic and Langfuse keys, Stripe,
npm, PyPI, Hugging Face and SonarQube tokens, GitHub and GitLab tokens, AWS access key ids, Slack
tokens, Slack and Teams incoming webhooks, Atlassian and Google API keys, an Entra app's client
secret, an Azure storage or Service Bus key and a SAS signature, 40 hex letters named as a key, a
password in a URL, a signed token, a private key, and a bearer or basic header. A key is found
wherever it sits, after `_`, a digit, a quote, a backslash or an escape, and only the short "sk-"
form glued to a letter is read as part of a word. Each is distinctive, so a person's plain words
never match one, and each runs in linear time.
contracts/fixtures/agent/key-shapes.json carries them, and platform-api refuses every one before
it keeps anything (ADR 0051)."""
KEY_SHAPES: Final = re.compile("|".join(KEY_SHAPE_SOURCES))
"""Refused in a person's words wherever the runtime checks them."""
GLUED_SK_KEY: Final = r"sk-[A-Za-z0-9_\-]{16,}"
"""An sk- key glued to a letter. Words such as "task-management-workflow" have this shape too, so
it is never refused, but the masker hides it: a few hidden letters in a trace cost less than a
leaked key."""
MASKED_SHAPES: Final = re.compile("|".join([*KEY_SHAPE_SOURCES, GLUED_SK_KEY]))
"""What the masker and the eval runner's redaction hide: every key shape, and an sk- key glued to a
letter."""

# A single large alternation tries every branch at every character. Separate searches let
# the regex engine use the literal prefixes of individual shapes. A plain expression
# is always checked. The case-insensitive parts are lowercase words in ASCII input.
_LONG_TRACE: Final = 4096
_SEARCHES: Final = tuple(
    (
        re.compile(source),
        re.compile(shape.part) if isinstance(shape, _Required) else None,
        isinstance(shape, _Required) and shape.ignore_case,
    )
    for source, shape in zip(
        (*KEY_SHAPE_SOURCES, GLUED_SK_KEY), (*_SHAPES, GLUED_SK_KEY), strict=True
    )
)


def _mask_long_ascii(text: str) -> str:
    lower = text.lower()
    found: re.Pattern[str] | None = None
    for pattern, required, ignore_case in _SEARCHES:
        if required and not required.search(lower if ignore_case else text):
            continue
        if pattern.search(text):
            if found is not None:
                # Preserve leftmost matches and the original order for overlaps.
                return MASKED_SHAPES.sub(MASKED, text)
            found = pattern
    return found.sub(MASKED, text) if found is not None else text


KEPT_KEY: Final = "<<kept by the platform>>"
"""What platform-api puts in a plan where a key stood, so the value never leaves it: in a block's
parameters, or as a setting's value. It is no setting's placeholder, so the drafter keeps it as it
is, and the fix's scope check refuses a change that touches it (ADR 0055)."""
SECRET_NAME_ENDS: Final = (
    "apikey",
    "accesskey",
    "privatekey",
    "secret",
    "password",
    "passwd",
    "passphrase",
    "token",
    "bearer",
    "authorization",
    "cookie",
    "credential",
    "credentials",
    "signature",
    "sessionid",
    "secretkey",
    "signingkey",
    "encryptionkey",
    "masterkey",
)
"""How the name of a parameter, a header or a query parameter that holds a key ends, once its
case and its separators are gone: accessToken, x-api-key and Authorization all do. A key needs
no known shape to be one, so platform-api keeps out the value under such a name too."""
CODE_PARAMETERS: Final = (
    "jsCode",
    "pythonCode",
    "functionCode",
    "code",
    "query",
    "sqlQuery",
    "command",
)
"""Parameters that hold code, a query or a command. A fix never changes one, and platform-api
keeps each out of a plan whole, as anything can stand in it, a key included."""
_SEPARATORS: Final = re.compile(r"[\s_.\-]")


def names_a_secret(name: str) -> bool:
    """Whether a parameter, header or query parameter with this name holds a key."""
    return _SEPARATORS.sub("", name).lower().endswith(SECRET_NAME_ENDS)


type Held = tuple[str, ...]


class Masker:
    """Replaces the exact value of every secret it knows, and anything shaped like a known key,
    with `[masked]`. The settings' secrets are known from the start. A secret handed over with a
    call is known while some trace holds it."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._fixed = frozenset(s for s in secrets if len(s) >= SHORTEST_SECRET)
        self._held: Counter[str] = Counter()
        self._lock = threading.Lock()
        self._pattern: tuple[re.Pattern[str], tuple[str, ...]] | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Masker:
        return cls(value.strip() for name, value in env.items() if SECRET_NAME.search(name))

    def hold(self, *secrets: str | None) -> Held:
        held = tuple(s for s in secrets if s is not None and len(s) >= SHORTEST_SECRET)
        with self._lock:
            self._held.update(held)
            self._pattern = None
        return held

    def release(self, held: Held) -> None:
        with self._lock:
            self._held.subtract(held)
            self._held = +self._held
            self._pattern = None

    def mask(self, text: str) -> str:
        with self._lock:
            if self._pattern is None:
                self._pattern = self._compile()
            pattern, exact = self._pattern
        # Unicode case folding and exact values (including their JSON spellings) always use
        # the original matcher. Both the pattern and the literals come from one locked snapshot.
        if (
            len(text) >= _LONG_TRACE
            and text.isascii()
            and not any(value in text for value in exact)
        ):
            return _mask_long_ascii(text)
        return pattern.sub(MASKED, text)

    def mask_data(self, data: Any) -> Any:
        """The same data with every string in it masked, for a span's input, output or metadata
        before the span holds it."""
        match data:
            case str():
                return self.mask(data)
            case BaseModel():
                return self.mask_data(data.model_dump(mode="json"))
            case Mapping():
                fields = cast(Mapping[object, Any], data)
                return {key: self.mask_data(value) for key, value in fields.items()}
            case list() | tuple():
                return [self.mask_data(item) for item in cast(Sequence[Any], data)]
            case _:
                return data

    def _compile(self) -> tuple[re.Pattern[str], tuple[str, ...]]:
        known = self._fixed | set(self._held)
        # A secret inside JSON text is written with its quotes and backslashes escaped.
        exact = {form for s in known for form in (s, json.dumps(s)[1:-1])}
        longest_first = sorted(exact, key=len, reverse=True)
        pattern = re.compile("|".join([*map(re.escape, longest_first), MASKED_SHAPES.pattern]))
        return pattern, tuple(longest_first)
