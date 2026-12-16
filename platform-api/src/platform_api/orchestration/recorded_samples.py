"""Recorded samples (ADR 0054, section 6): answers from a system that a scenario replays or varies.
A sample comes from a real run's read (n8n's execution data), from a mock, or is made up here.
Code scrubs every answer before it keeps one, and code varies the samples. The model never sees
an answer before it is scrubbed.

Each kind of answer has an allow list: the fields kept, each with a rule for its value. A field
the list doesn't name keeps its name alone, with a stand-in for whatever it holds, nested objects
and lists included, so a step that names a field can be told whether the system still sends it (ADR
0064). So people's names, emails, user and account ids, avatars and text people wrote are never
kept. The rules:

- version: kept when it looks like a version or a tag, such as 1.2.16, v1.9.8, n8n@2.4.2 or
  cli==0.4.37. It has a dotted number, no space and no email.
- time: kept when it is an ISO 8601 date, with or without a time.
- flag: kept when it is true or false, as a flag or as text.
- count: kept when it is a whole number.
- issue key: kept when it is a Jira key, such as SUP-12. A kept key keeps the real project's key
  before the dash, so a sample names the project, though no person.
- the tag again: a release's name is kept only when it is its tag. Any other name becomes the tag,
  since a title is text people wrote.
- one of: kept when it is one of a few fixed words, such as a Jira status. Any other text becomes
  the first of them.
- text: never kept. Any text becomes a fixed made-up value, since text people wrote may name
  anyone. A link is text too, and it is rebuilt on a made-up place, or becomes a fixed link.

A value its rule doesn't keep becomes a made-up one of the same type, never a field left out (ADR
0072). A field left out would look like one the system stopped sending. Nothing and empty text stay
as they are, since they say nothing about anyone. So does a masked key, so removing the details
twice gives the same as once.

A value longer than its field ever is, such as 80 characters for a version, is replaced before
any pattern reads it, so no value can make a pattern take long.

A value kept that has the shape of a key, such as a long run of letters and digits or a known
key's prefix, is masked, as traces are (agent-runtime's monitoring/masking.py).

Until the DevNet move, samples come only from open-internet sources and the practice Jira, never
from NCS data (ADR 0050).
"""

import hashlib
import json
import re
from collections import OrderedDict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, cast

from platform_api.orchestration.pack_defaults import parameters_as_n8n_runs
from platform_api.orchestration.write_actions import Json

type AnswerKind = Literal["github.release", "read.release", "read.page", "jira.issue"]
type Variation = Literal["suffix", "empty_field", "long_text"]
type Origin = Literal["made_up", "mock", "real_run"]

FAKE_LINK: Final = "https://sample.invalid/"
MASKED: Final = "[masked]"
RELEASE_NOTES: Final = "Release notes made up for a simulation."
PAGE_ID: Final = "100001"
PAGE_TITLE: Final = "A page made up for a simulation"
PAGE_TEXT: Final = "Page text made up for a simulation."
ISSUE_SUMMARY: Final = "An issue made up for a simulation"
FAKE_VERSION: Final = "1.2.16"
FAKE_TIME: Final = "2026-10-28T09:00:00Z"
FAKE_ISSUE_KEY: Final = "SIM-1"
FAKE_FLAG: Final = False
FAKE_COUNT: Final = 3
UNLISTED_TEXT: Final = "Made up for a simulation."
MOST_UNLISTED: Final = 2_000
"""The most fields outside its list a sample keeps the names of, counted over its items. A Jira
issue may have hundreds, and a practice request takes 2 MB."""
SUFFIX: Final = "-rc.1"
"""What "suffix" adds to a version: a pre-release mark, as many tags carry one."""
LONG_TEXT_LENGTH: Final = 5000
"""How long "long_text" makes a field, in characters."""
SAMPLE_ITEMS: Final = 100
"""The most items a sample keeps, newest first, as the Read block passes on at most 100."""
SAMPLE_LIMIT: Final = 200
"""The most samples a store keeps besides the made-up ones. A new one forgets the oldest."""

_VERSION: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+=@-]*$")
_DOTTED: Final = re.compile(r"\d+\.\d+")
_EMAIL: Final = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}|@(?!v?\d)")
"""An email, or an @ with no version after it."""
_TIME: Final = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
_FIELD_NAME: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_ISSUE_KEY: Final = re.compile(r"^[A-Z][A-Z0-9_]{0,19}-\d{1,9}$")
_KEY_SHAPE: Final = re.compile(
    r"[A-Za-z0-9+/=_-]{32,}"
    r"|(?<![A-Za-z0-9])"
    r"(?:sk-|gh[pousr]_|github_pat_|gl(?:pat|rt|dt)-|xox[abcdeprs]-|AKIA|ASIA|ATATT|AIza|eyJ)"
)
"""A long run of letters and digits, or the start of a key a vendor makes, as traces mask."""


@dataclass(frozen=True)
class Shaped:
    """Kept when the value is no longer than `longest` and has this shape, and holds `holds` when
    it names one. The length is checked first."""

    pattern: re.Pattern[str]
    longest: int
    fake: str
    holds: re.Pattern[str] | None = None


@dataclass(frozen=True)
class Flag:
    pass


@dataclass(frozen=True)
class Count:
    pass


@dataclass(frozen=True)
class SameAs:
    """Kept when it is the other field's value, else that value."""

    other: str
    fake: str
    """What it becomes when the other field isn't there."""


@dataclass(frozen=True)
class OneOf:
    words: tuple[str, ...]
    """Kept when it is one of these, else the first."""


@dataclass(frozen=True)
class Text:
    fake: str
    """What any text becomes."""


@dataclass(frozen=True)
class Rebuilt:
    """A link rebuilt from a kept field on a made-up place, else the fixed fake link."""

    link: str
    other: str


type Rule = Shaped | Flag | Count | SameAs | OneOf | Text | Rebuilt


@dataclass(frozen=True)
class AllowList:
    said: str
    """The answer as a person says it."""
    fields: Mapping[str, Rule]
    """Each field kept, by its dotted path, with its rule."""
    varies: Mapping[Variation, str]
    """For each variation it takes, the field it changes."""


ALLOW_LISTS: Final[Mapping[AnswerKind, AllowList]] = {
    "github.release": AllowList(
        "A GitHub release",
        {
            "tag_name": Shaped(_VERSION, 80, FAKE_VERSION, _DOTTED),
            "name": SameAs("tag_name", FAKE_VERSION),
            "published_at": Shaped(_TIME, 32, FAKE_TIME),
            "created_at": Shaped(_TIME, 32, FAKE_TIME),
            "html_url": Rebuilt("https://github.com/sample/sample/releases/tag/{}", "tag_name"),
            "prerelease": Flag(),
            "draft": Flag(),
            "body": Text(RELEASE_NOTES),
        },
        {"suffix": "tag_name", "empty_field": "name", "long_text": "body"},
    ),
    "read.release": AllowList(
        "A release our Read block read",
        {
            "kind": OneOf(("release",)),
            "id": Shaped(_VERSION, 80, FAKE_VERSION, _DOTTED),
            "name": SameAs("id", FAKE_VERSION),
            "published_at": Shaped(_TIME, 32, FAKE_TIME),
        },
        {"suffix": "id", "empty_field": "published_at", "long_text": "name"},
    ),
    "read.page": AllowList(
        "A Confluence page",
        {
            "kind": OneOf(("page",)),
            "id": Text(PAGE_ID),
            "title": Text(PAGE_TITLE),
            "version": Count(),
            "url": Text(FAKE_LINK),
            "text": Text(PAGE_TEXT),
        },
        {"empty_field": "title", "long_text": "text"},
    ),
    "jira.issue": AllowList(
        "A Jira issue",
        {
            "key": Shaped(_ISSUE_KEY, 30, FAKE_ISSUE_KEY),
            "fields.summary": Text(ISSUE_SUMMARY),
            "fields.status.name": OneOf(("To Do", "In Progress", "Done")),
            "fields.created": Shaped(_TIME, 32, FAKE_TIME),
            "fields.updated": Shaped(_TIME, 32, FAKE_TIME),
        },
        {"empty_field": "fields.status.name", "long_text": "fields.summary"},
    ),
}

_WHAT_VARIES: Final[Mapping[Variation, str]] = {
    "suffix": "version",
    "empty_field": "field to empty",
    "long_text": "text to make long",
}


def _masked(value: str) -> str:
    return MASKED if _KEY_SHAPE.search(value) else value


def _at(item: Mapping[str, Any], path: str) -> tuple[bool, object]:
    found: object = item
    for part in path.split("."):
        if not isinstance(found, dict) or part not in found:
            return False, None
        found = cast(dict[str, object], found)[part]
    return True, found


def _put(item: dict[str, Any], path: str, value: object) -> None:
    *parents, last = path.split(".")
    where = item
    for part in parents:
        where = where.setdefault(part, {})
    where[last] = value


def _typed_as(value: object, fake: str | int | bool) -> object:
    """The made-up value, in the type the value came in. A flag or a number that came as text is
    written out."""
    match value:
        case None:
            return None
        case str():
            return fake if isinstance(fake, str) else json.dumps(fake)
        case bool():
            return fake if isinstance(fake, bool) else False
        case int() | float():
            return 0 if isinstance(fake, str | bool) else fake
        case list():
            return []
        case _:
            return {}


def _kept(rule: Rule, value: object, item: Mapping[str, Any]) -> object:
    """The value the field keeps, or a made-up one of the same type. A rule that refers to another
    field reads it from what is already kept."""
    if value is None or value in ("", MASKED):
        return value
    match rule:
        case Flag():
            kept = isinstance(value, bool) or value in ("true", "false")
            return value if kept else _typed_as(value, FAKE_FLAG)
        case Count():
            whole = isinstance(value, int) and not isinstance(value, bool) and value >= 0
            return value if whole else _typed_as(value, FAKE_COUNT)
        case Shaped(pattern, longest, fake, holds):
            if not isinstance(value, str):
                return _typed_as(value, fake)
            if len(value) > longest or (holds is not None and holds.search(value) is None):
                return fake
            return _masked(value) if pattern.match(value) and not _EMAIL.search(value) else fake
        case SameAs(other, fake):
            present, own = _at(item, other)
            same = present and isinstance(value, str) and isinstance(own, str) and own
            return own if same else _typed_as(value, fake)
        case OneOf(words):
            return value if value in words else _typed_as(value, words[0])
        case Text(fake):
            return _typed_as(value, fake)
        case Rebuilt(link, other):
            present, own = _at(item, other)
            ok = present and isinstance(own, str) and own and own != MASKED
            return _typed_as(value, link.format(own) if ok else FAKE_LINK)


def scrub(answer: AnswerKind, items: Iterable[object]) -> tuple[dict[str, Json], ...]:
    """Each item as its allow list keeps it. Anything but an object is left out."""
    rules = ALLOW_LISTS[answer].fields
    scrubbed: list[dict[str, Json]] = []
    left = MOST_UNLISTED
    for raw in items:
        if not isinstance(raw, dict):
            continue
        given = cast(dict[str, Any], raw)
        kept: dict[str, Any] = {}
        # A rule that refers to another field comes after the rules that keep values as given.
        ordered = sorted(rules.items(), key=lambda pair: isinstance(pair[1], SameAs | Rebuilt))
        for path, rule in ordered:
            present, value = _at(given, path)
            if not present:
                continue
            _put(kept, path, _kept(rule, value, kept))
        for level, name, value in _unlisted(rules, given):
            if left > 0 and _plain(name):
                left -= 1
                _put(kept, f"{level}.{name}" if level else name, _stand_in(value))
        scrubbed.append({path: kept[path] for path in _order(rules, kept)})
    return tuple(scrubbed)


def _order(rules: Mapping[str, Rule], kept: Mapping[str, Any]) -> list[str]:
    """The kept top-level fields: the allow list's in its order, then the others."""
    tops = dict.fromkeys(path.split(".")[0] for path in rules)
    return [*(top for top in tops if top in kept), *(top for top in kept if top not in tops)]


def _unlisted(
    rules: Mapping[str, Rule], item: Mapping[str, Any]
) -> Iterator[tuple[str, str, object]]:
    """Each field the list doesn't name, as the object it is in, its name and its value: at the
    top, and inside an object the list looks into, such as a Jira issue's `fields`."""
    inside = dict.fromkeys(["", *(path.rsplit(".", 1)[0] for path in rules if "." in path)])
    for level in inside:
        there, held = (True, item) if level == "" else _at(item, level)
        if not there or not isinstance(held, dict):
            continue
        for name, value in cast(dict[str, object], held).items():
            path = f"{level}.{name}" if level else name
            if path not in rules and path not in inside:
                yield level, name, value


def _plain(name: str) -> bool:
    return _FIELD_NAME.fullmatch(name) is not None and not _KEY_SHAPE.search(name)


def _stand_in(value: object) -> Json:
    """What a field the list doesn't name holds in its place. A time stays a time and a yes or no
    as text stays one, so a step that moves to the field can still compare it. An object becomes
    nothing, so no step is said to miss a field inside it."""
    match value:
        case "":
            return ""
        case "true" | "false":
            return json.dumps(FAKE_FLAG)
        case str() if len(value) <= 32 and _TIME.match(value):
            return FAKE_TIME
        case str():
            return UNLISTED_TEXT
        case bool():
            return False
        case int() | float():
            return 0
        case list():
            return []
        case _:
            return None


def _names_all(answer: AnswerKind, given: Iterable[object], kept: Iterable[object]) -> bool:
    """Whether the kept items name every field the read had. They don't when a name isn't a plain
    one, or only an item past the first few has the field."""
    rules = ALLOW_LISTS[answer].fields

    def named(items: Iterable[object]) -> set[tuple[str, str]]:
        read = [cast(dict[str, Any], item) for item in items if isinstance(item, dict)]
        listed = {("", path) for item in read for path in rules if _at(item, path)[0]}
        return listed | {(at, name) for item in read for at, name, _ in _unlisted(rules, item)}

    return named(given) <= named(kept)


def vary(
    items: Sequence[Mapping[str, Json]], answer: AnswerKind, variations: Iterable[Variation]
) -> tuple[dict[str, Json], ...] | str:
    """The items with each variation made to the newest, which a release check reads first. The
    others stay as they are. A field the newest doesn't have, or that isn't text, stays so. Words
    when a variation can't be made."""
    allow = ALLOW_LISTS[answer]
    wanted = list(variations)
    copied = tuple(cast(dict[str, Json], json.loads(json.dumps(item))) for item in items)
    if not wanted:
        return copied
    if not copied:
        return "This sample has nothing to vary."
    first: dict[str, Any] = copied[0]
    for variation in wanted:
        path = allow.varies.get(variation)
        if path is None:
            what = _WHAT_VARIES[variation]
            return f"{allow.said} has no {what} to vary with “{variation}”."
        there, value = _at(first, path)
        if not there or not isinstance(value, str | None):
            continue
        match variation:
            case "suffix":
                _put(first, path, f"{value or ''}{SUFFIX}")
            case "empty_field":
                _put(first, path, "")
            case "long_text":
                start = f"{value} " if isinstance(value, str) and value else ""
                filler = "Long text made up for a simulation. "
                needed = LONG_TEXT_LENGTH - len(start)
                _put(first, path, (start + filler * (needed // len(filler) + 1))[:LONG_TEXT_LENGTH])
    return copied


OURS_READ = "CUSTOM.wabRead"
_READ_SOURCES: Final[Mapping[str, AnswerKind]] = {
    "github_releases": "read.release",
    "confluence_page": "read.page",
}


def answer_of(block: Mapping[str, Any]) -> AnswerKind | None:
    """What a read block gives, when an allow list covers it. None for anything else."""
    node_type = str(block.get("type"))
    parameters = cast(Mapping[str, object], block.get("parameters") or {})
    if node_type == OURS_READ:
        return _READ_SOURCES.get(str(parameters_as_n8n_runs(node_type, parameters)["source"]))
    resource, operation = parameters.get("resource"), parameters.get("operation")
    if node_type == "n8n-nodes-base.github" and resource == "release":
        return "github.release"
    if node_type == "n8n-nodes-base.jira" and resource in (None, "issue"):
        return "jira.issue" if operation in ("get", "getAll") else None
    return None


@dataclass(frozen=True)
class Sample:
    id: str
    answer: AnswerKind
    items: tuple[Mapping[str, Json], ...] = field(repr=False)
    origin: Origin
    block: str | None = None
    """The block it was recorded from, when it was."""
    whole: bool = False
    """Whether its items name every field the real read had, so a field they don't have is one
    the system doesn't send (ADR 0064)."""

    @property
    def fields(self) -> tuple[str, ...]:
        """The name of each field its items have, such as tag_name or fields.summary."""
        return tuple(dict.fromkeys(path for item in self.items for path in _paths(item)))


def _paths(item: Mapping[str, Json], at: str = "") -> Iterator[str]:
    for name, value in item.items():
        if isinstance(value, dict) and value:
            yield from _paths(value, f"{at}{name}.")
        else:
            yield f"{at}{name}"


def _made_up(answer: AnswerKind, *items: dict[str, Json]) -> Sample:
    return Sample(f"made_up.{answer}", answer, scrub(answer, items), "made_up")


MADE_UP: Final[Mapping[AnswerKind, Sample]] = {
    "github.release": _made_up(
        "github.release",
        {
            "tag_name": "1.2.16",
            "name": "1.2.16",
            "published_at": "2026-10-28T09:00:00Z",
            "created_at": "2026-10-28T08:00:00Z",
            "html_url": "https://github.com/sample/sample/releases/tag/1.2.16",
            "prerelease": False,
            "draft": False,
            "body": RELEASE_NOTES,
        },
        {
            "tag_name": "1.2.15",
            "name": "1.2.15",
            "published_at": "2026-10-27T02:00:00Z",
            "created_at": "2026-10-27T01:00:00Z",
            "html_url": "https://github.com/sample/sample/releases/tag/1.2.15",
            "prerelease": False,
            "draft": False,
            "body": RELEASE_NOTES,
        },
    ),
    "read.release": _made_up(
        "read.release",
        {"kind": "release", "id": "1.2.16", "name": "1.2.16", "published_at": "2026-10-28"},
        {"kind": "release", "id": "1.2.15", "name": "1.2.15", "published_at": "2026-10-27"},
    ),
    "read.page": _made_up(
        "read.page",
        {
            "kind": "page",
            "id": PAGE_ID,
            "title": PAGE_TITLE,
            "version": 3,
            "url": FAKE_LINK,
            "text": PAGE_TEXT,
        },
    ),
    "jira.issue": _made_up(
        "jira.issue",
        {
            "key": "SIM-1",
            "fields": {
                "summary": ISSUE_SUMMARY,
                "status": {"name": "To Do"},
                "created": "2026-10-28T09:00:00.000+0800",
                "updated": "2026-10-29T10:30:00.000+0800",
            },
        },
    ),
}
"""The samples a store starts with, made up to look like the mocks' own answers, so the templates
run before anything is recorded."""


def made_up_like(real: Sample) -> Sample:
    """The made-up sample of the same answer, in the shape the real one came in (ADR 0072): only
    the fields some real item has, each in the type it came as. A field that is empty in every
    real item keeps its made-up value, since nothing shows its type."""
    items: list[Mapping[str, Json]] = []
    for made_up in MADE_UP[real.answer].items:
        shaped: dict[str, Any] = {}
        for path in ALLOW_LISTS[real.answer].fields:
            came = [value for there, value in (_at(item, path) for item in real.items) if there]
            there, fake = _at(made_up, path)
            if came and there:
                typed = next((value for value in came if value not in (None, "")), fake)
                _put(shaped, path, _typed_as(typed, cast(Any, fake)))
        for item in real.items:
            for level, name, value in _unlisted(ALLOW_LISTS[real.answer].fields, item):
                _put(shaped, f"{level}.{name}" if level else name, value)
        items.append(shaped)
    return replace(real, id=f"{real.id}_shape", items=tuple(items), origin="made_up")


class RecordedSamples:
    """The samples a simulation may serve: the made-up ones, and those recorded since, each
    scrubbed before it is kept. In memory, as the simulation gateway keeps everything."""

    def __init__(self, limit: int = SAMPLE_LIMIT) -> None:
        self._limit = limit
        self._recorded: OrderedDict[str, Sample] = OrderedDict()

    def record(
        self,
        answer: AnswerKind,
        items: Iterable[object],
        origin: Origin,
        *,
        block: str | None = None,
        sample_id: str | None = None,
        whole: bool = False,
    ) -> Sample:
        """`whole` says the items are every item a real read gave."""
        given = list(items)
        kept = scrub(answer, given[:SAMPLE_ITEMS])
        if sample_id is None:
            text = json.dumps([answer, block, kept], sort_keys=True)
            sample_id = "smp_" + hashlib.sha256(text.encode()).hexdigest()[:16]
        whole = whole and _names_all(answer, given, kept)
        sample = Sample(sample_id, answer, kept, origin, block, whole)
        self._recorded.pop(sample_id, None)
        self._recorded[sample_id] = sample
        while len(self._recorded) > self._limit:
            self._recorded.popitem(last=False)
        return sample

    def get(self, sample_id: str) -> Sample | None:
        found = self._recorded.get(sample_id)
        if found is not None:
            return found
        return next((s for s in MADE_UP.values() if s.id == sample_id), None)

    def listed(self, answers: Collection[AnswerKind]) -> tuple[Sample, ...]:
        """The samples of these answers a scenario may serve: those recorded, newest first, then
        the made-up ones."""
        recorded = [s for s in reversed(self._recorded.values()) if s.answer in answers]
        return (*recorded, *(s for s in MADE_UP.values() if s.answer in answers))

    def for_block(self, block: str, answer: AnswerKind) -> Sample:
        """The newest sample recorded from this block, else the newest of its kind, else the
        made-up one."""
        newest_first = list(reversed(self._recorded.values()))
        fits = [s for s in newest_first if s.answer == answer]
        own = [s for s in fits if s.block == block]
        return (own or fits or [MADE_UP[answer]])[0]


def record_run(
    samples: RecordedSamples, version: Mapping[str, Any], run_data: Mapping[str, Any]
) -> tuple[Sample, ...]:
    """Records what each read block of a version returned in a real run, from n8n's execution
    data (`resultData.runData`), scrubbed. A block that read nothing, or failed, records nothing.
    An item with none of its answer's fields, such as the error a block passes on, isn't a read."""
    kept: list[Sample] = []
    for node in cast(list[Mapping[str, Any]], version.get("nodes") or []):
        answer = answer_of(node)
        name = str(node.get("name"))
        tries = run_data.get(name)
        if answer is None or not isinstance(tries, list) or not tries:
            continue
        last: object = cast(list[Any], tries)[-1]
        main = _at(cast(dict[str, Any], last), "data.main")[1] if isinstance(last, dict) else None
        exits = cast(list[Any], main) if isinstance(main, list) else []
        first = cast(list[Any], exits[0]) if exits and isinstance(exits[0], list) else []
        read = [cast(dict[str, Any], i).get("json") for i in first if isinstance(i, dict)]
        given = [cast(dict[str, Any], item) for item in read if isinstance(item, dict)]
        fields = ALLOW_LISTS[answer].fields
        items = [item for item in given if any(_at(item, path)[0] for path in fields)]
        if items:
            kept.append(samples.record(answer, items, "real_run", block=name, whole=True))
    return tuple(kept)
