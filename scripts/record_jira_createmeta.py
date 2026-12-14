"""Record one Jira project's create metadata as samples the practice Jira answers from (ADR 0067).

It only reads, with GET: the project's issue types for creating tickets, the fields of each issue
type, every page of each, what Jira says for a project that doesn't exist, and on Data Center the
server version. Cloud is REST v3 and Data Center REST v2 (Jira 8.4 or later).

Each answer goes through an allow list before anything is written. A field the list doesn't name
is left out, whatever it holds:

- an issue type keeps its id, its name and whether it is a subtask;
- a field keeps fieldId, key, required, hasDefaultValue, operations and schema's type, items,
  system and custom. A system field keeps its name. A custom field's name becomes "Custom field N",
  unless it is one of Jira's own names on CUSTOM_NAMES. A custom type that isn't Atlassian's own
  becomes APP_FIELD_TYPE, since an in-house app's name can say whose Jira it is;
- allowed values, default values, links, avatars, descriptions and configuration are dropped;
- an error keeps its shape, but each of Jira's words becomes LEFT_OUT;
- the server version keeps version, versionNumbers and deploymentType.

Then it refuses to write anything when the scrubbed text still holds the site's host name, the
Cloud site's name, the email, the token, a web address, or anything shaped like an email, an
Atlassian account id or a key (contracts/fixtures/agent/key-shapes.json). It never prints a secret
or any of Jira's answers, only counts, statuses and its own words.

Settings, from the environment:

    JIRA_CONTRACT_URL      the site, https only, such as https://example.atlassian.net
    JIRA_CONTRACT_FLAVOR   cloud or datacenter
    JIRA_CONTRACT_TOKEN    a Cloud API token, or a Data Center personal access token
    JIRA_CONTRACT_EMAIL    the account's email, for Cloud
    JIRA_CONTRACT_PROJECT  the project's key

usage: python3 -I -B scripts/record_jira_createmeta.py [--issue-types "Task, Bug"] [--out DIR]

It writes <DIR>/<flavor>/, by default under contracts/fixtures/jira-createmeta/, and replaces only
the files it makes. docs/evidence/jira-createmeta/README.md says how to run it and what it keeps.
It runs on Python 3.12, as GitHub's runners have it. Exits 0 when written, 1 when Jira's answers
can't be recorded or the scrubbed text still holds a secret, and 2 for a missing or wrong setting.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "contracts" / "fixtures" / "jira-createmeta"
KEY_SHAPES = ROOT / "contracts" / "fixtures" / "agent" / "key-shapes.json"
FLAVORS = ("cloud", "datacenter")
UNKNOWN_PROJECT = "ZZWABNONE"
"""A project key no site has, to record what Jira answers for one that doesn't exist."""
PAGE_SIZE = 50
"""Jira's default page on both flavors, so every Jira takes it."""
MAX_PAGES = 40
"""A Jira that is still paging after this many pages is refused, not followed for ever."""
TIMEOUT_SECONDS = 30
LEFT_OUT = "Jira's words, left out."
APP_FIELD_TYPE = "app:custom-field-type"
"""What a custom field type becomes when it isn't one of Atlassian's own."""
ATLASSIAN_TYPES = ("com.atlassian.", "com.pyxis.greenhopper.")
CUSTOM_NAMES = frozenset(
    {
        "Component",
        "Components",
        "Component/s",
        "Sprint",
        "Epic Link",
        "Epic Name",
        "Story Points",
        "Story point estimate",
        "Start date",
        "Team",
        "Flagged",
    }
)
"""Names of custom fields that Jira or Jira Software makes, so they name no team or person."""
ENVELOPE_INTS = ("startAt", "maxResults", "total", "start", "size")
ENVELOPE_FLAGS = ("isLast", "last")
LIST_KEYS = ("issueTypes", "fields", "values", "results")
"""Where each flavor puts a page's items: Cloud's issueTypes and fields, Data Center's values."""
DEPLOYMENT_TYPES = frozenset({"Server", "DataCenter", "Cloud"})
GENERIC_LABELS = frozenset({"jira", "www", "atlassian", "confluence"})

_ID = re.compile(r"^[0-9]{1,20}$")
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9 ./&()'_-]{0,59}$")
_FIELD_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
_WORD = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
_OPERATION = re.compile(r"^[a-z]{1,20}$")
_CUSTOM_TYPE = re.compile(r"^[A-Za-z0-9._:-]{1,160}$")
_VERSION = re.compile(r"^[0-9]{1,4}(?:\.[0-9]{1,6}){1,3}(?:-[A-Za-z0-9]{1,20})?$")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
"""The first email address in a value, such as inside [me@x.com](mailto:me@x.com)."""
_ADDRESS = re.compile(r"https://[^\s\[\]()<>\"'`]+")
"""The first https address in a value, up to a space, bracket, quote or angle bracket."""
_PROJECT = re.compile(r"^[A-Z][A-Z0-9_]{1,254}$")
_EMAIL_SHAPE = re.compile(r"[^@\s\"']+@[^@\s\"']+\.[A-Za-z]{2,}")
_ACCOUNT_ID_SHAPE = re.compile(
    r"(?<![0-9A-Za-z])(?:[0-9a-f]{24}|[0-9]{6}:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"
    r"(?![0-9A-Za-z])"
)


class RecordError(Exception):
    """Jira's answers can't be recorded. The message is our own words, never Jira's."""


@dataclass(frozen=True)
class Answer:
    status: int
    body: Any


type Get = Callable[[str, Mapping[str, int]], Answer]
"""One GET of a path under the site, such as /rest/api/3/serverInfo, with its query."""


@dataclass(frozen=True)
class Settings:
    url: str
    flavor: str
    token: str
    email: str | None
    project: str

    @classmethod
    def read(cls, env: Mapping[str, str]) -> Settings | list[str]:
        """The settings, or what is missing or wrong, by name and never by value."""
        url = env.get("JIRA_CONTRACT_URL", "").strip()
        found = _ADDRESS.search(url)
        if found is not None:
            # A secret saved with something around the address, such as quotes, a markdown
            # link, NAME= in front or an unseen character: take the first https address.
            url = found.group(0)
        url = url.rstrip("/")
        if url and "://" not in url:
            url = "https://" + url  # a site saved as its bare name, such as example.atlassian.net
        flavor = env.get("JIRA_CONTRACT_FLAVOR", "").strip().lower()
        token = env.get("JIRA_CONTRACT_TOKEN", "").strip().strip("\"'`").strip()
        email_found = _EMAIL.search(env.get("JIRA_CONTRACT_EMAIL", ""))
        # An email saved as a markdown or mailto link keeps only the address.
        email = email_found.group(0) if email_found is not None else None
        project = env.get("JIRA_CONTRACT_PROJECT", "").strip()
        problems = []
        try:
            parts = urllib.parse.urlsplit(url)
        except ValueError:
            return ["JIRA_CONTRACT_URL can't be read as an address."]
        if not url:
            problems.append("JIRA_CONTRACT_URL is missing.")
        elif not parts.scheme:
            problems.append(
                "JIRA_CONTRACT_URL must start with https:// (check for a stray character before it)."
            )
        elif parts.scheme != "https":
            problems.append(f"JIRA_CONTRACT_URL must start with https://, not {parts.scheme}://.")
        elif "@" in parts.netloc:
            problems.append("JIRA_CONTRACT_URL must have no user name in it.")
        elif not parts.hostname:
            problems.append("JIRA_CONTRACT_URL has no site name.")
        elif parts.query or parts.fragment:
            problems.append("JIRA_CONTRACT_URL must have no query or fragment.")
        if not flavor:
            problems.append("JIRA_CONTRACT_FLAVOR is missing: cloud or datacenter.")
        elif flavor not in FLAVORS:
            problems.append("JIRA_CONTRACT_FLAVOR must be cloud or datacenter.")
        if not token:
            problems.append("JIRA_CONTRACT_TOKEN is missing.")
        if flavor != "datacenter" and email is None:
            problems.append("JIRA_CONTRACT_EMAIL is missing, and Cloud needs it.")
        if not project:
            problems.append("JIRA_CONTRACT_PROJECT is missing.")
        elif _PROJECT.match(project) is None:
            problems.append("JIRA_CONTRACT_PROJECT must be a Jira project key, such as SCRUM.")
        if not problems and flavor == "cloud" and (parts.path or "").strip("/"):
            # Jira Cloud's API sits at the site root, so a saved page address such as a board
            # keeps only its site.
            url = f"https://{parts.netloc}"
        return problems or cls(url, flavor, token, email, project)

    @property
    def api(self) -> str:
        return "/rest/api/3" if self.flavor == "cloud" else "/rest/api/2"

    @property
    def auth_header(self) -> str:
        if self.flavor == "cloud":
            pair = f"{self.email}:{self.token}".encode()
            return "Basic " + base64.b64encode(pair).decode()
        return f"Bearer {self.token}"

    @property
    def host(self) -> str:
        return (urllib.parse.urlsplit(self.url).hostname or "").lower()


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect is answered as it is, so the token never goes to another address."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def http_get(base_url: str, auth_header: str) -> Get:
    """GETs under base_url, signed in, with no redirect followed and no retry."""
    opener = urllib.request.build_opener(_NoRedirects())

    def get(path: str, params: Mapping[str, int]) -> Answer:
        query = urllib.parse.urlencode(dict(params))
        url = base_url.rstrip("/") + path + (f"?{query}" if query else "")
        request = urllib.request.Request(
            url,
            method="GET",
            headers={"Authorization": auth_header, "Accept": "application/json"},
        )
        try:
            with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                return Answer(response.status, _json(response.read()))
        except urllib.error.HTTPError as error:
            try:
                return Answer(error.code, _json(error.read()))
            finally:
                error.close()
        except OSError as error:
            raise RecordError("Jira could not be reached.") from error

    return get


def _json(raw: bytes) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class Pages:
    """Every page of one paged answer: the first page's envelope, all items, how many pages."""

    envelope: Mapping[str, Any]
    list_keys: tuple[str, ...]
    items: list[Any]
    pages: int


def read_pages(get: Get, path: str) -> Pages:
    """Reads every page of a paged createmeta answer. Cloud says total, Data Center isLast."""
    items: list[Any] = []
    envelope: Mapping[str, Any] = {}
    list_keys: tuple[str, ...] = ()
    for page in range(1, MAX_PAGES + 1):
        start = len(items)
        answer = get(path, {"startAt": start, "maxResults": PAGE_SIZE})
        if answer.status != 200:
            hint = (
                " Check that the project key is right and the account can create issues in it."
                if answer.status == 404
                else ""
            )
            raise RecordError(f"Jira answered {answer.status} to a createmeta call.{hint}")
        body = answer.body if isinstance(answer.body, dict) else {}
        keys = tuple(k for k in LIST_KEYS if isinstance(body.get(k), list))
        if not keys:
            raise RecordError("Jira answered a createmeta call with no list of items.")
        if page == 1:
            envelope, list_keys = body, keys
        chunk = body[keys[0]]
        items.extend(chunk)
        total = body.get("total")
        last = body.get("isLast", body.get("last"))
        if not chunk or last is True or (isinstance(total, int) and len(items) >= total):
            return Pages(envelope, list_keys, items, page)
        if last is None and not isinstance(total, int) and len(chunk) < PAGE_SIZE:
            return Pages(envelope, list_keys, items, page)
    raise RecordError(f"Jira was still paging after {MAX_PAGES} pages.")


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _match(pattern: re.Pattern[str], value: object) -> str | None:
    return value if isinstance(value, str) and pattern.match(value) else None


def _without_none(kept: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in kept.items() if v is not None}


def scrub_issue_type(raw: object) -> dict[str, Any]:
    item = raw if isinstance(raw, dict) else {}
    id_ = _match(_ID, item.get("id")) or "unreadable"
    name = _match(_NAME, item.get("name")) or f"Issue type {id_}"
    return _without_none({"id": id_, "name": name, "subtask": _flag(item.get("subtask"))})


@dataclass
class CustomNames:
    """Each custom field's made-up name, the same in every issue type's sample."""

    names: dict[str, str] = field(default_factory=dict)

    def of(self, field_id: str) -> str:
        if field_id not in self.names:
            self.names[field_id] = f"Custom field {len(self.names) + 1}"
        return self.names[field_id]


def _schema(raw: object) -> dict[str, Any]:
    schema = raw if isinstance(raw, dict) else {}
    custom = _match(_CUSTOM_TYPE, schema.get("custom"))
    if custom is not None and not custom.startswith(ATLASSIAN_TYPES):
        custom = APP_FIELD_TYPE
    return _without_none(
        {
            "type": _match(_WORD, schema.get("type")),
            "items": _match(_WORD, schema.get("items")),
            "system": _match(_WORD, schema.get("system")),
            "custom": custom,
        }
    )


def scrub_field(raw: object, names: CustomNames) -> dict[str, Any]:
    item = raw if isinstance(raw, dict) else {}
    raw_id = item.get("fieldId", item.get("key"))
    field_id = _match(_FIELD_ID, raw_id)
    schema = _schema(item.get("schema"))
    custom = "custom" in schema or (field_id or "").startswith("customfield_")
    if field_id is None:
        field_id = "unreadable_" + names.of(str(raw_id)).rsplit(" ", 1)[1]
        custom = True
    name = _match(_NAME, item.get("name"))
    if custom and name not in CUSTOM_NAMES:
        name = names.of(field_id)
    key = item.get("key")
    operations = item.get("operations")
    return _without_none(
        {
            "fieldId": field_id,
            "key": None if key is None else (field_id if key == raw_id else _match(_FIELD_ID, key)),
            "name": name or field_id,
            "required": _flag(item.get("required")),
            "hasDefaultValue": _flag(item.get("hasDefaultValue")),
            "operations": [op for op in operations if _match(_OPERATION, op)]
            if isinstance(operations, list)
            else None,
            "schema": schema,
        }
    )


def scrub_error(raw: object) -> dict[str, Any]:
    body = raw if isinstance(raw, dict) else {}
    kept: dict[str, Any] = {}
    messages = body.get("errorMessages")
    if isinstance(messages, list):
        kept["errorMessages"] = [LEFT_OUT for _ in messages]
    errors = body.get("errors")
    if isinstance(errors, dict):
        kept["errors"] = {k: LEFT_OUT for k in errors if _match(_FIELD_ID, k)}
    return kept


def scrub_server_info(raw: object) -> dict[str, Any]:
    body = raw if isinstance(raw, dict) else {}
    numbers = body.get("versionNumbers")
    deployment = body.get("deploymentType")
    return _without_none(
        {
            "version": _match(_VERSION, body.get("version")),
            "versionNumbers": [n for n in numbers if isinstance(n, int) and 0 <= n < 100000]
            if isinstance(numbers, list)
            else None,
            "deploymentType": deployment if deployment in DEPLOYMENT_TYPES else None,
        }
    )


def _merged(pages: Pages, items: list[Any]) -> dict[str, Any]:
    """One answer holding every page's items, in the envelope of Jira's first page."""
    kept: dict[str, Any] = {}
    for key in ENVELOPE_INTS:
        if isinstance(pages.envelope.get(key), int) and not isinstance(
            pages.envelope.get(key), bool
        ):
            kept[key] = pages.envelope[key]
    for key in ENVELOPE_FLAGS:
        if isinstance(pages.envelope.get(key), bool):
            kept[key] = True
    for key, value in (("startAt", 0), ("start", 0), ("total", len(items)), ("size", len(items))):
        if key in kept:
            kept[key] = value
    for key in pages.list_keys:
        kept[key] = items
    return kept


def _slug(name: str, id_: str, taken: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or f"issue-type-{id_}"
    if slug in taken:
        slug = f"{slug}-{id_}"
    taken.add(slug)
    return slug


def _key_shapes() -> list[re.Pattern[str]]:
    shapes = json.loads(KEY_SHAPES.read_text())["shapes"]
    return [re.compile(shape) for shape in shapes]


def leaks(texts: Mapping[str, str], settings: Settings) -> list[str]:
    """What the scrubbed texts still hold that they must not, by kind and never by value."""
    joined = "\n".join(texts.values())
    lowered = joined.lower()
    found: list[str] = []
    host = settings.host
    label = host.split(".", 1)[0]
    site_name = host.endswith(".atlassian.net") and len(label) >= 3
    if host and host in lowered:
        found.append("the site's host name")
    elif site_name and label not in GENERIC_LABELS and label in lowered:
        found.append("the site's name")
    if settings.email and settings.email.lower() in lowered:
        found.append("the account's email")
    if settings.token and settings.token in joined:
        found.append("the token")
    if _EMAIL_SHAPE.search(joined):
        found.append("something shaped like an email")
    if _ACCOUNT_ID_SHAPE.search(joined):
        found.append("something shaped like an Atlassian account id")
    if "://" in joined:
        found.append("a web address")
    if any(shape.search(joined) for shape in _key_shapes()):
        found.append("something shaped like a key")
    return found


@dataclass
class Recording:
    files: dict[str, Any] = field(default_factory=dict)
    pages: dict[str, int] = field(default_factory=dict)


def record(get: Get, settings: Settings, wanted: Sequence[str]) -> Recording:
    """Reads and scrubs every answer. Nothing unscrubbed leaves this function."""
    recording = Recording()
    base = f"{settings.api}/issue/createmeta/{settings.project}/issuetypes"
    listed = read_pages(get, base)
    types = [scrub_issue_type(raw) for raw in listed.items]
    recording.files["issuetypes.200.json"] = _merged(listed, types)
    recording.pages["issuetypes.200.json"] = listed.pages
    print(f"Read {len(types)} issue types in {listed.pages} page(s).")
    raw_ids = [raw.get("id") if isinstance(raw, dict) else None for raw in listed.items]
    chosen = [
        (t, i) for t, i in zip(types, raw_ids, strict=True) if not wanted or t["name"] in wanted
    ]
    missing = [name for name in wanted if name not in {t["name"] for t, _ in chosen}]
    if missing:
        raise RecordError(f"{len(missing)} of the issue types asked for is not in the project.")
    names = CustomNames()
    taken: set[str] = set()
    for number, (issue_type, raw_id) in enumerate(chosen, start=1):
        if _match(_ID, raw_id) is None:
            raise RecordError(f"Issue type {number} has an id that can't be read.")
        fields = read_pages(get, f"{base}/{raw_id}")
        name = f"fields-{_slug(issue_type['name'], issue_type['id'], taken)}.200.json"
        recording.files[name] = _merged(fields, [scrub_field(raw, names) for raw in fields.items])
        recording.pages[name] = fields.pages
        print(
            f"Read {len(fields.items)} fields for issue type {number} of {len(chosen)} "
            f"in {fields.pages} page(s)."
        )
    unknown = get(f"{settings.api}/issue/createmeta/{UNKNOWN_PROJECT}/issuetypes", {})
    recording.files[f"unknown-project.{unknown.status}.json"] = scrub_error(unknown.body)
    print(f"Jira answered {unknown.status} for a project that doesn't exist.")
    if settings.flavor == "datacenter":
        info = get(f"{settings.api}/serverInfo", {})
        if info.status != 200:
            raise RecordError(f"Jira answered {info.status} to the server version call.")
        recording.files["serverinfo.200.json"] = scrub_server_info(info.body)
    return recording


def _owned(name: str) -> bool:
    """The files a recording makes, and so replaces. A browse-only sample isn't one."""
    return (
        name == "sample.json"
        or re.match(
            r"^(?:issuetypes|fields-[a-z0-9-]+|unknown-project|serverinfo)\.[0-9]{3}\.json$", name
        )
        is not None
    )


def render(recording: Recording, settings: Settings, today: str) -> dict[str, str]:
    files = dict(recording.files)
    files["sample.json"] = {
        "source": "recorded",
        "recorded_on": today,
        "flavor": settings.flavor,
        "api": settings.api.rsplit("/", 1)[1],
        "pages": recording.pages,
    }
    return {
        f"{settings.flavor}/{name}": json.dumps(body, indent=2, ensure_ascii=False) + "\n"
        for name, body in sorted(files.items())
    }


def diagnose(get: Get, settings: Settings) -> list[str]:
    """Why a recording failed, in yes, no and counts only: the logs are public, so never a
    project's key or name, the site or the account."""
    lines = []
    me = get(f"{settings.api}/myself", {})
    lines.append(f"The account signs in: {'yes' if me.status == 200 else f'no ({me.status})'}.")
    if me.status != 200:
        return lines
    project = get(f"{settings.api}/project/{settings.project}", {})
    lines.append(
        f"Project {settings.project} is visible to it: "
        f"{'yes' if project.status == 200 else f'no ({project.status})'}."
    )
    if settings.flavor == "cloud":
        seen = get(f"{settings.api}/project/search", {"maxResults": 1})
        total = seen.body.get("total") if isinstance(seen.body, dict) else None
        if seen.status == 200 and isinstance(total, int):
            lines.append(f"It can see {total} project(s) in all.")
    return lines


def record_to(get: Get, settings: Settings, out: Path, wanted: Sequence[str]) -> int:
    try:
        recording = record(get, settings, wanted)
    except RecordError as error:
        print(f"Nothing was written. {error}", file=sys.stderr)
        for line in diagnose(get, settings):
            print(line, file=sys.stderr)
        return 1
    today = datetime.now(UTC).date().isoformat()
    texts = render(recording, settings, today)
    found = leaks(texts, settings)
    if found:
        for kind in found:
            print(f"Refused to write: the scrubbed samples still hold {kind}.", file=sys.stderr)
        return 1
    folder = out / settings.flavor
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if old.is_file() and _owned(old.name):
            old.unlink()
    for name, text in texts.items():
        (out / name).write_text(text, encoding="utf-8")
    print(f"Wrote {len(texts)} files to {settings.flavor}/.")
    return 0


def _names(raw: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n.strip() for n in raw.split(",") if n.strip()))


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record Jira create metadata (ADR 0067).")
    parser.add_argument("--issue-types", default="", help="names, comma separated; empty is all")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    settings = Settings.read(os.environ if env is None else env)
    if isinstance(settings, list):
        for problem in settings:
            print(problem, file=sys.stderr)
        return 2
    get = http_get(settings.url, settings.auth_header)
    return record_to(get, settings, args.out, _names(args.issue_types))


if __name__ == "__main__":
    sys.exit(main())
