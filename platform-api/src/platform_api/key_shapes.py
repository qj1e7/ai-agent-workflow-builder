"""Every shape of a key or token platform-api knows (ADR 0061, section 5). A value of one of these
shapes stops a version (the checker's `key_shaped`), is refused in a person's words, an answer and a
read-back from n8n, and is hidden in a report, since real keys never go into the sandbox. It is
hidden in a stop's words too, as they are written and as they are read."""

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import cast

RUNTIME_KEY_SHAPES = (
    r"sk-ant-[A-Za-z0-9_\-]{8,}",
    r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{40,}",
    r"sk-lf-[0-9a-f\-]{36}",
    r"sk-or-v1-[0-9a-f]{64}",
    r"(?=sk-)(?:(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4})|(?<=[%=][0-9A-Fa-f]{2})|(?<![A-Za-z]))"
    r"sk-[A-Za-z0-9_\-]{16,}",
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
    r"[A-Za-z0-9_~.]{3}\dQ~[A-Za-z0-9_~.\-]{31,34}",
    r"hooks\.slack\.com/(?:services|triggers|workflows)/[A-Za-z0-9_/\-]+",
    r"webhook\.office\.com/[A-Za-z0-9@_/\-]+",
    r"ATATT[A-Za-z0-9_=\-]{16,}",
    r"AIza[A-Za-z0-9_\-]{35}",
    r"(?i:accountkey|sharedaccesskey)=[A-Za-z0-9+/=]{32,}",
    r"sig=[A-Za-z0-9%+/=_\-]{40,}",
    r"(?i:token|key|secret|password|pat|auth)\b\W{1,10}[0-9a-f]{40}\b",
    r":\\?/\\?/[^\s:/@]*:[^\s/@]+@",
    r"(?:(?<=\\)(?![bfnrt]|u[0-9A-Fa-f]{4})|(?<=\\[bfnrt])|(?<=\\u[0-9A-Fa-f]{4})"
    r"|(?<![A-Za-z0-9_\-\\]))"
    r"(?=[A-Za-z0-9_\-]*?eyJ)[A-Za-z0-9_\-]++\.eyJ[A-Za-z0-9_\-]++\.[A-Za-z0-9_\-]+",
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----(?:[^"\\-]|\\(?!")|-(?!----END))*+'
    r"(?:-----END [A-Z ]*PRIVATE KEY-----"
    r'|(?:(?:\\[nr]|[\s",+])++[A-Za-z0-9+/=]{16,}+(?!\\?"\s*:))*+)',
    r"(?i:bearer)\s+(?=[A-Za-z._~\-]*[0-9+/=]|[A-Za-z]{24})[A-Za-z0-9._~+/=\-]{8,}",
    r"(?i:basic)\s+(?=[A-Za-z]*[0-9+/=])[A-Za-z0-9+/=]{8,}",
)
"""The agent runtime's masker's shapes, each as it writes it in
contracts/fixtures/agent/key-shapes.json. A test holds the two lists together."""
KEY_SHAPE_SOURCES = (
    *RUNTIME_KEY_SHAPES,
    r"\b(?i:token|key|secret|sig|password|api[_-]?key)=(?!\s*\{\{)[^&\s\"']{8,}",
    r"(?i:api[_-]?key|token|secret|password|passwd)\s*[:=]\s*(?!\{\{)[^&\s\"']{16,}",
    r"(?i:authorization)\s*[:=]\s*[A-Za-z]+\s+(?!\{\{)[^&\s\"']{16,}",
)
"""Every shape of a key or token platform-api knows: the runtime's, a key or password in a query,
and one in a header such as Azure OpenAI's "api-key: ..." or "Authorization: token ...". The
masker leaves the last two out, as a model's own words in a trace often read like them. An n8n
expression, which starts with {{, is never a key. Nor is a git commit's 40 hex letters on its own,
so a person may paste one."""
KEY_SHAPE = re.compile("|".join(KEY_SHAPE_SOURCES))
"""Refused in a person's words, an answer and a read-back from n8n, and hidden in a report."""
HIDDEN = "(hidden, looks like a key)"
_JIRA_FIELD = re.compile(r"(?i:key)=customfield_\d+\W*")
"""Jira's own id of a field, as in "key=customfield_10010 can't be set": what a person needs to
find the field, and never a key."""


def keys_hidden(words: str) -> str:
    """A stop's words with anything shaped like a key hidden, as n8n quotes values the run read."""
    return KEY_SHAPE.sub(lambda m: m[0] if _JIRA_FIELD.fullmatch(m[0]) else HIDDEN, words)


def all_texts(value: object) -> Iterable[str]:
    """Every string in a document, a key of a mapping included."""
    match value:
        case str():
            yield value
        case Mapping():
            for key, inner in cast(Mapping[object, object], value).items():
                yield from all_texts(key)
                yield from all_texts(inner)
        case list() | tuple():
            for inner in cast(Sequence[object], value):
                yield from all_texts(inner)
        case _:
            return


def shaped_like_a_key(value: object) -> bool:
    """Whether any string in it, a key of a mapping included, is shaped like a key."""
    return any(KEY_SHAPE.search(text) for text in all_texts(value))
